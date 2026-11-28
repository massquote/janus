"""Claude Code sessions: open a new one, list the open ones, bring one to the front.

open_agent() starts Claude Code in WSL, in AGENT_DIR (the WSL home by default), in its own terminal window. Claude
Code in WSL has Janus registered at user level (wsl_bridge.py), so every session opened here
connects to Janus by itself.

list_sessions() / focus_session() back the session list in the cube's right-click menu.
Claude Code writes its session title into the terminal title after a mark: "✳" when it
is waiting for you, a turning half-circle (◐ ◓ ◑ ◒) while it works. Windows Terminal shows that as
the tab title, so the tabs whose title starts with such a mark are the open sessions and say what
each one is doing. Tab names come from UI Automation, which Janus keeps off Qt's thread, so the
read runs on a short-lived worker thread.
"""

import logging
import shutil
import subprocess
import threading

import win32gui

from .config import AGENT_COMMAND, AGENT_DIR, AGENT_DISTRO
from .engine import procenv

log = logging.getLogger("janus.agents")

TERMINAL_CLASS = "CASCADIA_HOSTING_WINDOW_CLASS"  # every Windows Terminal window
WAITING_MARK = "✳"
WORKING_MARKS = set("◐◓◑◒✶✻✽✢·")


def command() -> list[str]:
    """The terminal command line: Windows Terminal if installed, otherwise a plain console."""
    # bash -lic: a login, interactive shell, so ~/.local/bin (where claude lives) and nvm are set up.
    # When Claude exits, the window stays open on a shell in the same folder.
    # No ';' here: Windows Terminal would read it as its own command separator.
    inner = f"{AGENT_COMMAND} || true && exec bash -l"
    wsl = ["wsl.exe", "-d", AGENT_DISTRO, "--cd", AGENT_DIR, "--", "bash", "-lic", inner]
    wt = shutil.which("wt.exe", path=procenv.clean_env().get("PATH"))
    if wt:
        return [wt, "-w", "new", "new-tab", "--title", "Claude agent", *wsl]
    return wsl


def open_agent(hub=None) -> None:
    args = command()
    try:
        kw = {} if args[0].lower().endswith("wt.exe") else {"creationflags": subprocess.CREATE_NEW_CONSOLE}
        procenv.popen(args, **kw)
        log.info("Opened a new Claude agent: %s", args)
    except Exception as e:
        log.exception("Could not open a new Claude agent")
        if hub is not None:
            hub.notify.emit("Could not open a Claude agent", str(e)[:200])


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
