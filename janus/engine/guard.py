"""Protected apps: hard limits that no Claude session can override.

MetaTrader (terminal.exe / terminal64.exe) is protected: Janus may read it, navigate it and
open charts or indicators, but it refuses anything that could place, change or close a trade.

- Element actions (click, toggle, select, set text) are refused when the element or its window
  is named like a trading action (Buy, Sell, Close, Modify, Order, Trade, One Click...).
- Raw mouse clicks/drags over a protected app are refused: MT4 charts can carry one-click
  BUY/SELL buttons that exist only as pixels.
- F9 (MT4's New Order) and any typing into order windows are refused.

Add more apps with the JANUS_PROTECTED_APPS environment variable (comma-separated exe names).
"""

import ctypes
import os
import re

import psutil
import win32gui
import win32process
from mcp.server.mcpserver.exceptions import ToolError

from .. import audit

PROTECTED_APPS = {"terminal.exe", "terminal64.exe"} | {
    a.strip().lower() for a in os.environ.get("JANUS_PROTECTED_APPS", "").split(",") if a.strip()
}
TRADE_WORDS = re.compile(
    r"\b(buy|sell|close|modify|place|order|orders|trade|trading|one[- ]?click|delete|"
    r"stop ?loss|take ?profit|pending)\b", re.I)
BLOCKED_KEYS = {"f9"}  # MT4: New Order
GA_ROOT = 2


def _app(hwnd: int) -> str:
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return psutil.Process(pid).name().lower()
    except Exception:  # noqa: BLE001
        return ""


_approver = None  # set by the server: asks the user on the amber card (Hub.guard_override)


def set_approver(fn) -> None:
    global _approver
    _approver = fn


def request(why: str) -> bool:
    """Ask the user to lift the guard for one action (or 2 minutes). Never self-approved."""
    return bool(_approver and _approver(why))


def _refuse(why: str, **details) -> None:
    if request(why):
        return  # the user allowed this one action; the guard is back on afterwards
    audit.record("guard_refused", why=why, **details)
    raise ToolError(
        f"PROTECTED_APP: {why} The user declined (or didn't answer) the guard override card. "
        "Don't retry; ask the user what they want."
    )


def check_element(ref: str, element_info) -> None:
    try:
        from pywinauto.controls.uiawrapper import UIAWrapper

        top = UIAWrapper(element_info).top_level_parent()
        hwnd = top.handle
    except Exception:  # noqa: BLE001
        hwnd = element_info.handle or 0
    if not hwnd or _app(hwnd) not in PROTECTED_APPS:
        return
    name = element_info.name or ""
    title = win32gui.GetWindowText(hwnd)
    if TRADE_WORDS.search(name) or TRADE_WORDS.search(title):
        _refuse(f'"{name or element_info.control_type}" in "{title}" looks like a trading control.',
                element=ref, name=name, window=title)


def check_point(x: int, y: int) -> None:
    hwnd = win32gui.WindowFromPoint((int(x), int(y)))
    root = ctypes.windll.user32.GetAncestor(hwnd, GA_ROOT) if hwnd else 0
    if root and _app(root) in PROTECTED_APPS:
        _refuse(f"Raw mouse input over {win32gui.GetWindowText(root)!r} is blocked (charts can hold "
                "one-click Buy/Sell buttons). Use element tools to navigate.", x=x, y=y)


def check_keys(hwnd: int, keys: str = "", typing: bool = False) -> None:
    if not hwnd or _app(hwnd) not in PROTECTED_APPS:
        return
    title = win32gui.GetWindowText(hwnd)
    if TRADE_WORDS.search(title):
        _refuse(f"Keyboard input into {title!r} is blocked.", window=title)
    pressed = {p.strip().lower() for combo in keys.split(",") for p in combo.split("+")}
    if pressed & BLOCKED_KEYS:
        _refuse("F9 opens MetaTrader's New Order window.", keys=keys)
    if typing:
        focus = win32gui.GetWindowText(hwnd)
        if TRADE_WORDS.search(focus):
            _refuse(f"Typing into {focus!r} is blocked.", window=focus)
