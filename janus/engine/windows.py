"""Finding windows by handle, title or app name."""

import ctypes
import os

import psutil
import win32gui
import win32process
from mcp.server.mcpserver.exceptions import ToolError

OWN_PID = os.getpid()
_dwm = ctypes.windll.dwmapi
DWMWA_CLOAKED = 14


def is_cloaked(hwnd: int) -> bool:
    """Suspended Store apps and windows on other virtual desktops are 'visible' but not drawn."""
    val = ctypes.c_int(0)
    _dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return val.value != 0


def _info(hwnd: int) -> dict:
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    try:
        app = psutil.Process(pid).name()
    except psutil.Error:
        app = "?"
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    return {
        "handle": hwnd, "title": win32gui.GetWindowText(hwnd), "app": app, "pid": pid,
        "x": l, "y": t, "width": r - l, "height": b - t,
        "minimized": bool(win32gui.IsIconic(hwnd)),
        "foreground": hwnd == win32gui.GetForegroundWindow(),
    }


def visible_windows(include_own: bool = False) -> list[dict]:
    out: list[dict] = []

    def visit(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd) and not is_cloaked(hwnd):
            info = _info(hwnd)
            if include_own or info["pid"] != OWN_PID:
                out.append(info)
        return True

    win32gui.EnumWindows(visit, None)
    return out


def resolve(window: str | int | None) -> dict:
    """Turn a handle, a title (or part of one), or an app name into one window.

    Empty means the window currently in front.
    """
    if window in (None, "", 0):
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            raise ToolError("No window is in front right now. Pass a window title or handle.")
        return _info(hwnd)
    if isinstance(window, int) or str(window).isdigit():
        hwnd = int(window)
        if not win32gui.IsWindow(hwnd):
            raise ToolError(f"No window with handle {hwnd}. Call list_windows for current handles.")
        return _info(hwnd)

    q = str(window).lower()
    wins = visible_windows()
    for test in (
        lambda w: w["title"].lower() == q,
        lambda w: q in w["title"].lower(),
        lambda w: w["app"].lower() in (q, q + ".exe"),
    ):
        hits = [w for w in wins if test(w)]
        if hits:
            hits.sort(key=lambda w: (not w["foreground"], w["minimized"]))
            return hits[0]
    titles = ", ".join(f'"{w["title"][:40]}"' for w in wins[:12])
    raise ToolError(f'No window matches "{window}". Open windows: {titles}')
