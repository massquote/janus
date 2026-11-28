"""Actions: windows, elements, apps, commands, clipboard.

`should_stop` is a callable from the server that turns True when F10 is pressed;
anything that takes time checks it.
"""

import os
import shutil
import subprocess
import threading
import time

import psutil
import win32clipboard
import win32con
import win32gui
from mcp.server.mcpserver.exceptions import ToolError

from . import chrome, guard, inputs_send, procenv, see, windows


# ---------------------------------------------------------------- helpers
def uac_pending() -> bool:
    """True while a Windows admin (UAC) prompt is open. Only the user can answer it."""
    return any(p.info["name"] and p.info["name"].lower() == "consent.exe"
               for p in psutil.process_iter(["name"]))


def _stopped(should_stop) -> None:
    if should_stop():
        raise ToolError("STOPPED_BY_USER: F10 was pressed during this action.")


def _with_timeout(fn, seconds: float):
    """Run a UI Automation call that can block (e.g. Invoke on a button that opens a modal
    dialog). Returns (finished, result)."""
    box: dict = {}

    def run():
        see._com()
        try:
            box["result"] = fn()
        except Exception as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        return False, None
    if "error" in box:
        raise box["error"]
    return True, box.get("result")


# ---------------------------------------------------------------- windows
def focus_window(window) -> dict:
    from pywinauto.controls.hwndwrapper import HwndWrapper

    win = windows.resolve(window)
    if win["minimized"]:
        win32gui.ShowWindow(win["handle"], win32con.SW_RESTORE)
    HwndWrapper(win["handle"]).set_focus()
    time.sleep(0.15)
    now = windows.resolve(win["handle"])
    return {"focused": now["foreground"], "window": now}


def window_action(window, action: str, x, y, width, height) -> dict:
    win = windows.resolve(window)
    h = win["handle"]
    action = action.lower()
    if action == "minimize":
        win32gui.ShowWindow(h, win32con.SW_MINIMIZE)
    elif action == "maximize":
        win32gui.ShowWindow(h, win32con.SW_MAXIMIZE)
    elif action == "restore":
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
    elif action == "close":
        win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)  # polite close: the app may ask to save
    elif action in ("move", "resize"):
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
        win32gui.MoveWindow(h, win["x"] if x is None else x, win["y"] if y is None else y,
                            win["width"] if width is None else width,
                            win["height"] if height is None else height, True)
    else:
        raise ToolError("action must be minimize, maximize, restore, close, move or resize")
    time.sleep(0.3)
    try:
        after = windows.resolve(h)
    except ToolError:
        after = None
    return {"action": action, "window_after": after,
            "note": "Closed." if action == "close" and after is None else ""}


def wait_for_window(title: str, timeout: float, gone: bool, should_stop) -> dict:
    end = time.time() + timeout
    while True:
        _stopped(should_stop)
        try:
            win = windows.resolve(title)
        except ToolError:
            win = None
        if (win is None) == gone:
            return {"found": not gone, "window": win, "uac_prompt_open": uac_pending()}
        if time.time() > end:
            return {"found": gone, "timed_out": True, "window": win, "uac_prompt_open": uac_pending()}
        time.sleep(0.4)


# ---------------------------------------------------------------- elements
def _wrapper(ref: str):
    from pywinauto.controls.uiawrapper import UIAWrapper

    see._com()
    return UIAWrapper(see.element(ref))


def _center(w) -> tuple[int, int]:
    r = w.rectangle()
    if r.width() <= 0 or r.height() <= 0:
        raise ToolError("That element has no size on screen (hidden or scrolled away).")
    return r.left + r.width() // 2, r.top + r.height() // 2


def _bring_front(w) -> None:
    try:
        top = w.top_level_parent()
        if top.handle and win32gui.GetForegroundWindow() != top.handle:
            focus_window(top.handle)
    except Exception:  # noqa: BLE001
        pass


def click_element(ref: str, button: str, double: bool, method: str) -> dict:
    w = _wrapper(ref)
    guard.check_element(ref, w.element_info)
    name, ctype = w.element_info.name, w.element_info.control_type
    use_invoke = method == "invoke" or (
        method == "auto" and button == "left" and not double
        and ctype in ("Button", "MenuItem", "Hyperlink", "SplitButton")
    )
    if use_invoke:
        try:
            finished, _ = _with_timeout(w.invoke, 4.0)
            return {"clicked": ref, "name": name, "type": ctype, "how": "invoke",
                    "note": "" if finished else "Invoked; it is still busy (a dialog probably opened)."}
        except ToolError:
            raise
        except Exception:  # noqa: BLE001
            if method == "invoke":
                raise ToolError(f"{ref} can't be invoked; try method='mouse'.") from None
    _bring_front(w)
    x, y = _center(w)
    guard.check_point(x, y)
    inputs_send.click(x, y, button, 2 if double else 1)
    return {"clicked": ref, "name": name, "type": ctype, "how": "mouse", "x": x, "y": y}


def element_action(ref: str, action: str) -> dict:
    w = _wrapper(ref)
    if action.lower() != "scroll_into_view":
        guard.check_element(ref, w.element_info)
    action = action.lower()
    ops = {
        "invoke": lambda: w.invoke(),
        "toggle": lambda: w.toggle(),
        "select": lambda: w.select(),
        "expand": lambda: w.expand(),
        "collapse": lambda: w.collapse(),
        "focus": lambda: w.set_focus(),
        "scroll_into_view": lambda: w.iface_scroll_item.ScrollIntoView(),
    }
    if action not in ops:
        raise ToolError(f"action must be one of: {', '.join(ops)}")
    try:
        finished, _ = _with_timeout(ops[action], 4.0)
    except Exception as e:  # noqa: BLE001
        raise ToolError(f"{action} isn't supported by {ref} ({w.element_info.control_type}): {e}") from None
    out = {"element": ref, "action": action, "name": w.element_info.name}
    if action == "toggle":
        try:
            out["toggle_state"] = w.get_toggle_state()
        except Exception:  # noqa: BLE001
            pass
    if not finished:
        out["note"] = "Still busy (a dialog probably opened)."
    return out


def set_text(ref: str, text: str, should_stop) -> dict:
    w = _wrapper(ref)
    guard.check_element(ref, w.element_info)
    try:
        finished, _ = _with_timeout(lambda: w.iface_value.SetValue(text), 4.0)
        return {"element": ref, "how": "value", "set": True}
    except Exception:  # noqa: BLE001
        pass
    _bring_front(w)
    x, y = _center(w)
    guard.check_point(x, y)
    inputs_send.click(x, y)
    inputs_send.press_keys("ctrl+a, delete", should_stop)
    _stopped(should_stop)
    if text:
        inputs_send.paste_text(text)
    return {"element": ref, "how": "pasted", "characters": len(text)}


def wait_for_element(window, name: str, control_type: str, timeout: float, should_stop) -> dict:
    end = time.time() + timeout
    while True:
        _stopped(should_stop)
        try:
            hits = see.find_elements(window, name, control_type, "", 5)
        except ToolError:
            hits = []
        if hits:
            return {"found": True, "elements": hits}
        if time.time() > end:
            return {"found": False, "timed_out": True, "uac_prompt_open": uac_pending()}
        time.sleep(0.5)


# ---------------------------------------------------------------- apps, files, commands
def launch_app(target: str, args: str, wait_seconds: float, should_stop) -> dict:
    before = {w["handle"] for w in windows.visible_windows()}
    exe = shutil.which(target)
    if exe and chrome.is_chrome(exe):
        try:  # Chrome only ever starts in the chrome_profile setting's profile
            args = chrome.with_profile(args)
        except chrome.ProfileNotFound as e:
            raise ToolError(str(e)) from None
    if exe:
        proc = procenv.popen(f'"{exe}" {args}'.strip(), cwd=os.path.dirname(exe) or None)
        how, pid = "process", proc.pid
    else:
        if args:
            raise ToolError(f'"{target}" isn\'t a program on PATH, so args can\'t be passed. '
                            "Give the full path to the .exe.")
        looks_like_path = (len(target) > 2 and target[1] == ":") or target.startswith(("\\", "."))
        if looks_like_path and not os.path.exists(os.path.expandvars(target)):
            raise ToolError(f'Nothing found at "{target}".')
        try:  # documents, folders, URLs, ms-settings:, shell:AppsFolder\... (web pages: chrome_profile)
            procenv.shell_open(target)
        except chrome.ProfileNotFound as e:
            raise ToolError(str(e)) from None
        how, pid = "shell", None

    new: list[dict] = []
    end = time.time() + wait_seconds
    while time.time() < end and not new:
        _stopped(should_stop)
        time.sleep(0.4)
        if uac_pending():
            return {"launched": target, "how": how, "pid": pid, "uac_prompt_open": True,
                    "note": "A Windows admin prompt is open. Only the user can approve it; "
                            "wait with wait_for_window, then check again."}
        new = [w for w in windows.visible_windows() if w["handle"] not in before]
    if new:
        # Keep watching briefly: a console window can appear before the app's real window, and
        # some apps (Windows 11 Notepad, browsers) merge a new window into an existing one.
        settle = time.time() + 2.0
        while time.time() < settle:
            time.sleep(0.4)
            new = [w for w in windows.visible_windows() if w["handle"] not in before]
        new.sort(key=lambda w: w["app"].lower() in ("conhost.exe", "windowsterminal.exe", "openconsole.exe")
                 or w["title"].lower().endswith(".exe"))  # app windows first, consoles last
    return {"launched": target, "how": how, "pid": pid, "new_windows": new,
            "note": "" if new else (
                f"No new window stayed open within {wait_seconds:g}s. The app may still be starting, "
                "or it opened inside a window that already existed (Windows 11 Notepad and browsers "
                "add a tab instead). Check list_windows before typing anywhere.")}


def open_path(path: str, select: bool) -> dict:
    p = os.path.expandvars(os.path.expanduser(path))
    if not os.path.exists(p):
        raise ToolError(f"Path not found: {p}")
    if select:
        procenv.popen(["explorer.exe", "/select,", p])
    else:
        try:
            procenv.shell_open(p)  # HTML files open in the chrome_profile Chrome profile
        except chrome.ProfileNotFound as e:
            raise ToolError(str(e)) from None
    return {"opened": p, "selected_in_explorer": select}


def run_powershell(command: str, timeout: float, cwd: str, should_stop) -> dict:
    proc = procenv.popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        cwd=cwd or None, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
    )
    end = time.time() + timeout
    while proc.poll() is None:
        if should_stop() or time.time() > end:
            for child in psutil.Process(proc.pid).children(recursive=True):
                child.kill()
            proc.kill()
            out, err = proc.communicate()
            why = "STOPPED_BY_USER (F10)" if should_stop() else f"timed out after {timeout:g}s"
            return {"exit_code": None, "stopped": why, "stdout": out[-6000:], "stderr": err[-3000:]}
        time.sleep(0.1)
    out, err = proc.communicate()
    return {"exit_code": proc.returncode, "stdout": out[-8000:], "stderr": err[-4000:],
            "truncated": len(out) > 8000}


def clipboard_get() -> dict:
    win32clipboard.OpenClipboard()
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            return {"text": text[:20000], "truncated": len(text) > 20000}
        return {"text": None, "note": "The clipboard holds no text."}
    finally:
        win32clipboard.CloseClipboard()


def clipboard_set(text: str) -> dict:
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    return {"copied_characters": len(text)}
