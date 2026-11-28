"""Claude Code sessions: open a new one, list the open ones, bring one to the front.

open_agent() starts Claude Code in WSL, in AGENT_DIR (the projects root by default, where it runs as
the coordinator), in its own terminal window. Claude
Code in WSL has Janus registered at user level (wsl_bridge.py), so every session opened here
connects to Janus by itself.

open_project() starts it the same way in one folder under PROJECTS_DIR (~/projects by default);
projects lists those folders in the background, so the "Open Claude in project" submenu never waits.

list_sessions() / focus_session() back the session list in the cube's right-click menu.
Claude Code writes its session title into the terminal title after a mark: "✳" when it
is waiting for you, a turning half-circle (◐ ◓ ◑ ◒) while it works. Windows Terminal shows that as
the tab title, so the tabs whose title starts with such a mark are the open sessions and say what
each one is doing. Tab names come from UI Automation, which Janus keeps off Qt's thread, so the
read runs on a short-lived worker thread.

The terminals open with the "Janus Claude" Windows Terminal profile (a smaller font) at
TERMINAL_SIZE. Windows Terminal has no font-size flag, so ensure_profile() writes the profile as a
JSON fragment that Windows Terminal reads; if that can't be done, the default profile is used.
"""

import json
import logging
import os
import shutil
import subprocess
import threading
import unicodedata
from pathlib import Path

import win32gui

from .config import (
    AGENT_COMMAND,
    AGENT_DIR,
    AGENT_DISTRO,
    PROJECTS_DIR,
    TERMINAL_FONT_SIZE,
    TERMINAL_SIZE,
)
from .engine import procenv

log = logging.getLogger("janus.agents")

TERMINAL_CLASS = "CASCADIA_HOSTING_WINDOW_CLASS"  # every Windows Terminal window
WAITING_MARK = "✳"
WORKING_MARKS = set("◐◓◑◒✶✻✽✢·")


# ---------------------------------------------------------------- terminal profile
PROFILE_NAME = "Janus Claude"
PROFILE_GUID = "{0b2f20d1-0bde-4af6-8400-a4fd69943102}"  # fixed, so the profile keeps its identity


def fragment_path() -> Path:
    """Where Windows Terminal looks for Janus's settings fragment (read when it starts)."""
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return base / "Microsoft" / "Windows Terminal" / "Fragments" / "Janus" / "janus.json"


def fragment() -> dict:
    """The fragment: one profile, hidden from the new-tab dropdown, with the smaller font."""
    size = int(TERMINAL_FONT_SIZE) if float(TERMINAL_FONT_SIZE).is_integer() else TERMINAL_FONT_SIZE
    return {
        "$help": "Written by Janus for the Claude terminals it opens; rewritten when out of date.",
        "profiles": [{"guid": PROFILE_GUID, "name": PROFILE_NAME, "hidden": True,
                      "font": {"size": size}}],
    }


def ensure_profile() -> bool:
    """Write the fragment if it is missing or out of date. True when it is in place."""
    path = fragment_path()
    text = json.dumps(fragment(), indent=4) + "\n"
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
        log.info("Wrote the Windows Terminal profile fragment %s", path)
        return True
    except OSError as e:
        log.warning("could not write the Windows Terminal fragment %s: %r", path, e)
        return False


def command(cwd: str | None = None, title: str = "claude: coordinator") -> list[str]:
    """The terminal command line: Windows Terminal if installed, otherwise a plain console.

    cwd (default AGENT_DIR) goes to wsl.exe as its own --cd argument and never into the bash
    string, so a folder name can't add shell commands."""
    # bash -lic: a login, interactive shell, so ~/.local/bin (where claude lives) and nvm are set up.
    # When Claude exits, the window stays open on a shell in the same folder.
    # No ';' here: Windows Terminal would read it as its own command separator.
    inner = f"{AGENT_COMMAND} || true && exec bash -l"
    wsl = ["wsl.exe", "-d", AGENT_DISTRO, "--cd", AGENT_DIR if cwd is None else cwd,
           "--", "bash", "-lic", inner]
    wt = shutil.which("wt.exe", path=procenv.clean_env().get("PATH"))
    if not wt:
        return wsl
    # --size is a global option: it goes before the new-tab subcommand
    profile = ["-p", PROFILE_GUID] if ensure_profile() else []
    return [wt, "-w", "new", "--size", TERMINAL_SIZE, "new-tab", *profile, "--title", title, *wsl]


def open_agent(hub=None, cwd: str | None = None, title: str = "claude: coordinator") -> None:
    args = command(cwd, title)
    try:
        kw = {} if args[0].lower().endswith("wt.exe") else {"creationflags": subprocess.CREATE_NEW_CONSOLE}
        procenv.popen(args, **kw)
        log.info("Opened a new Claude agent: %s", args)
    except Exception as e:
        log.exception("Could not open a new Claude agent")
        if hub is not None:
            hub.notify.emit("Could not open a Claude agent", str(e)[:200])


# ---------------------------------------------------------------- projects
# Windows Terminal splits its command line at ';' (even inside quotes) and re-quotes the wsl.exe
# arguments itself, so a name with ; " or \ can't be passed through it reliably. Such folders are
# listed but can't be clicked.
_WT_UNSAFE = set(';"\\')
_LIST_TIMEOUT = 60  # a cold WSL start can take a while; this runs off the Qt thread anyway
_MISSING = 3  # exit code of the list script when the folder isn't there

# Run with `sh -c SCRIPT sh DIR`: DIR arrives as $1, never as part of the script. wsl.exe --cd isn't
# used here because it quietly falls back to / when the folder is missing.
_LIST_SCRIPT = (
    'd=$1; case $d in "~") d=$HOME;; "~/"*) d=$HOME/${d#"~/"};; esac; '
    'cd -- "$d" 2>/dev/null || exit 3; '
    'exec find -L . -mindepth 1 -maxdepth 1 -type d -printf "%f\\0" 2>/dev/null'
)


class ProjectsMissing(Exception):
    """The projects folder isn't there (or isn't a folder)."""


def parse_projects(raw: bytes) -> list[str]:
    """Folder names from find's NUL-separated output: hidden ones left out, sorted A-Z ignoring case."""
    names = {n for n in raw.decode("utf-8", errors="replace").split("\0")
             if n and not n.startswith(".") and "/" not in n}
    return sorted(names, key=lambda n: (n.casefold(), n))


def launchable(name: str) -> bool:
    """Can this folder name go through Windows Terminal to wsl.exe intact?"""
    return bool(name) and not any(
        c in _WT_UNSAFE or c == "\ufffd" or unicodedata.category(c) in ("Cc", "Cf") for c in name)


def project_path(name: str) -> str:
    return f"{PROJECTS_DIR.rstrip('/')}/{name}"


def read_projects() -> list[str]:
    """The folders directly inside PROJECTS_DIR, read through wsl.exe (slow on a cold start).
    Raises ProjectsMissing when the folder isn't there, other errors when WSL can't be asked."""
    args = ["wsl.exe", "-d", AGENT_DISTRO, "-e", "sh", "-c", _LIST_SCRIPT, "sh", PROJECTS_DIR]
    p = procenv.popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                      stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        out, _ = p.communicate(timeout=_LIST_TIMEOUT)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise
    if p.returncode == _MISSING:
        raise ProjectsMissing(PROJECTS_DIR)
    if p.returncode != 0 and not out:
        raise OSError(f"wsl.exe exited with {p.returncode}")
    return parse_projects(out)


class Projects:
    """The last known project list, read again in the background whenever asked (start-up and
    every time a menu opens). The menu shows snapshot() at once and never waits for WSL.

    state: "unknown" (not read yet), "ok", or "missing" (the folder isn't there, or WSL couldn't
    be asked and nothing was known before). version goes up each time the list changes."""

    def __init__(self, reader=read_projects) -> None:
        self._reader = reader
        self._lock = threading.Lock()
        self._state, self._names = "unknown", []
        self._busy = False
        self.version = 0

    def snapshot(self) -> tuple[str, list[str]]:
        with self._lock:
            return self._state, list(self._names)

    def refresh(self) -> None:
        """Read the list again on a worker thread (at most one at a time)."""
        with self._lock:
            if self._busy:
                return
            self._busy = True
        threading.Thread(target=self._run, daemon=True, name="janus-projects").start()

    def _run(self) -> None:
        try:
            try:
                state, names = "ok", self._reader()
            except ProjectsMissing:
                state, names = "missing", []
            except Exception as e:  # noqa: BLE001 - WSL slow or broken: keep what we had
                log.warning("could not list projects in %s: %r", PROJECTS_DIR, e)
                with self._lock:
                    if self._state == "ok":
                        return
                state, names = "missing", []
            with self._lock:
                if (state, names) != (self._state, self._names):
                    self._state, self._names = state, names
                    self.version += 1
        finally:
            with self._lock:
                self._busy = False


projects = Projects()


def open_project(name: str, hub=None) -> None:
    """Open Claude in one project folder under PROJECTS_DIR."""
    if not launchable(name) or "/" in name or name in (".", ".."):
        log.warning("not opening project %r: its name can't be passed safely", name)
        if hub is not None:
            hub.notify.emit("Can't open this project", "Its folder name has ; \" or \\ in it.")
        return
    open_agent(hub, cwd=project_path(name), title=f"claude: {name}")


# ---------------------------------------------------------------- open sessions
def parse_title(title: str) -> dict | None:
    """{"task", "state"} for a Claude Code terminal title, None for any other title."""
    t = (title or "").strip()
    if len(t) < 2 or (len(t) > 1 and t[1] != " "):
        return None
    mark, task = t[0], t[2:].strip()
    if mark == WAITING_MARK:
        state = "waiting"
    elif mark in WORKING_MARKS or 0x2801 <= ord(mark) <= 0x28FF:  # braille spinner frames
        state = "working"
    else:
        return None
    return {"task": task or "Claude Code", "state": state}


def order(sessions: list[dict]) -> list[dict]:
    """Sessions waiting for you first, then working ones; otherwise keep the window order."""
    return sorted(sessions, key=lambda s: s["state"] != "waiting")


def terminal_windows() -> list[int]:
    """Windows Terminal windows on this desktop, front-most first (minimised ones included)."""
    from .engine.windows import is_cloaked

    out: list[int] = []

    def visit(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == TERMINAL_CLASS
                and not is_cloaked(hwnd)):
            out.append(hwnd)
        return True

    win32gui.EnumWindows(visit, None)
    return out


def _tab_items(hwnd: int) -> list:
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo

    return UIAWrapper(UIAElementInfo(hwnd)).descendants(control_type="TabItem")


def _on_worker(fn, timeout: float):
    """Run fn on a fresh thread with COM set up (UI Automation stays off Qt's thread)."""
    box: dict = {}

    def run():
        from .engine.see import _com

        _com()
        try:
            box["result"] = fn()
        except Exception as e:  # noqa: BLE001 - reported to the caller as None
            box["error"] = e

    t = threading.Thread(target=run, daemon=True, name="janus-sessions")
    t.start()
    t.join(timeout)
    if "error" in box:
        log.warning("session scan failed: %r", box["error"])
    return box.get("result")


def _scan(hwnds: list[int]) -> list[dict]:
    out = []
    for h in hwnds:
        try:
            titles = [t.window_text() for t in _tab_items(h)]
        except Exception:  # noqa: BLE001 - a busy or closing window: fall back to its title
            titles = []
        if not titles:
            titles = [win32gui.GetWindowText(h)]
        for i, title in enumerate(titles):
            s = parse_title(title)
            if s:
                out.append({**s, "handle": h, "tab": i, "tabs": len(titles)})
    return out


def list_sessions(timeout: float = 1.5) -> list[dict]:
    """Open Claude sessions, one per terminal tab: {task, state, handle, tab, tabs}.

    If UI Automation is slow or fails, falls back to each window's own title (its active tab)."""
    hwnds = terminal_windows()
    if not hwnds:
        return []
    found = _on_worker(lambda: _scan(hwnds), timeout)
    if found is None:
        found = []
        for h in hwnds:
            s = parse_title(win32gui.GetWindowText(h))
            if s:
                found.append({**s, "handle": h, "tab": 0, "tabs": 1})
    return order(found)


_warmed = threading.Event()


def warm_up() -> None:
    """Load UI Automation once in the background at start-up (about 2 s cold, 0.1 s after), so
    the first right-click doesn't wait for it."""
    if _warmed.is_set():
        return
    _warmed.set()
    ensure_profile()  # in place before the first launch, so Windows Terminal can load it
    projects.refresh()
    threading.Thread(target=lambda: _on_worker(lambda: _scan(terminal_windows()), 30),
                     daemon=True, name="janus-sessions-warmup").start()


def focus_session(session: dict) -> None:
    """Bring a session's window to the front and switch to its tab (in the background)."""
    threading.Thread(target=_focus, args=(session,), daemon=True, name="janus-focus").start()


def _focus(session: dict) -> None:
    from .engine import act, see

    see._com()
    h = session["handle"]
    try:
        if not win32gui.IsWindow(h):
            log.info("session window %s is gone", h)
            return
        if session.get("tabs", 1) > 1:
            tabs = _tab_items(h)
            # the tab may have moved since the menu opened: match the task first, then the position
            pick = next((t for t in tabs if (parse_title(t.window_text()) or {}).get("task")
                         == session["task"]), None)
            if pick is None and session["tab"] < len(tabs):
                pick = tabs[session["tab"]]
            if pick is not None:
                pick.select()
        act.focus_window(h)
    except Exception:
        log.exception("could not bring session %r to the front", session.get("task"))
