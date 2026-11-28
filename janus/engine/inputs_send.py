"""Keyboard and mouse input through Win32 SendInput."""

import ctypes
import time
from ctypes import wintypes

from mcp.server.mcpserver.exceptions import ToolError

user32 = ctypes.windll.user32
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSE = {  # button -> (down flag, up flag)
    "left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040),
}
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000

VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "capslock": 0x14, "printscreen": 0x2C, "apps": 0x5D, "menu": 0x5D,
    "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
EXTENDED = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27, 0x5B, 0x5D, 0x2C}
MODIFIERS = {"ctrl", "control", "shift", "alt", "win", "windows"}
FORBIDDEN = {"f10": "F10 is Janus's kill switch; pressing it would stop Janus."}


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise ToolError("Windows blocked the input (an admin window may be in front; Janus "
                        "runs without admin rights and can't send input to admin windows).")


def _key(vk: int, up: bool = False) -> INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
    return INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(vk, 0, flags, 0, 0)))


def _unicode(unit: int, up: bool = False) -> INPUT:
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
    return INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, unit, flags, 0, 0)))


def _vk_for(name: str) -> int:
    n = name.strip().lower()
    if n in FORBIDDEN:
        raise ToolError(FORBIDDEN[n])
    if n in VK:
        return VK[n]
    if len(name.strip()) == 1:
        res = user32.VkKeyScanW(ord(name.strip()))
        if res != -1:
            return res & 0xFF
    raise ToolError(f'Unknown key "{name}". Use names like ctrl, shift, alt, win, enter, esc, tab, '
                    "f5, up, pagedown, a, 1.")


def press_keys(combo_list: str, should_stop) -> list[str]:
    """'ctrl+s' or a comma-separated sequence like 'ctrl+a, delete, enter'."""
    done = []
    for combo in [c.strip() for c in combo_list.split(",") if c.strip()]:
        if should_stop():
            break
        parts = [p for p in combo.split("+") if p.strip()] or ["+"]
        vks = [_vk_for(p) for p in parts]
        _send(*[_key(v) for v in vks], *[_key(v, up=True) for v in reversed(vks)])
        done.append(combo)
        time.sleep(0.05)
    return done


def paste_text(text: str) -> None:
    """Type by pasting: put text on the clipboard, Ctrl+V, then restore the old clipboard text.
    Exact and instant in almost every app (injected keystrokes get dropped by slow apps)."""
    import win32clipboard
    import win32con

    def get():
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            return None
        finally:
            win32clipboard.CloseClipboard()

    def put(value: str) -> None:
        for _ in range(10):  # another app may hold the clipboard for a moment
            try:
                win32clipboard.OpenClipboard()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.05)
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(value, win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()

    old = get()
    put(text)
    time.sleep(0.05)
    _send(_key(0x11), _key(0x56), _key(0x56, up=True), _key(0x11, up=True))
    time.sleep(0.25)  # let the app read the clipboard before it is restored
    if old is not None:
        put(old)


def type_text(text: str, interval: float, should_stop) -> int:
    """Type text keystroke by keystroke (Unicode). Slow apps drop fast injected keys, so keep
    interval >= 0.02 s. Returns how many characters were typed."""
    typed = 0
    for ch in text:
        if should_stop():
            break
        if ch == "\r":
            continue
        if ch == "\n":
            _send(_key(0x0D), _key(0x0D, up=True))
        elif ch == "\t":
            _send(_key(0x09), _key(0x09, up=True))
        else:
            units = ch.encode("utf-16-le")
            codes = [int.from_bytes(units[i:i + 2], "little") for i in range(0, len(units), 2)]
            _send(*[_unicode(c) for c in codes], *[_unicode(c, up=True) for c in codes])
        typed += 1
        if interval:
            time.sleep(interval)
    return typed


def _mouse(flags: int, data: int = 0) -> INPUT:
    return INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)))


def move(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))


def click(x: int, y: int, button: str = "left", clicks: int = 1) -> None:
    if button not in MOUSE:
        raise ToolError("button must be left, right or middle")
    down, up = MOUSE[button]
    move(x, y)
    time.sleep(0.03)
    for _ in range(max(1, clicks)):
        _send(_mouse(down), _mouse(up))
        time.sleep(0.06)


def drag(x1: int, y1: int, x2: int, y2: int, button: str, duration: float, should_stop) -> None:
    down, up = MOUSE[button]
    move(x1, y1)
    time.sleep(0.05)
    _send(_mouse(down))
    try:
        steps = max(5, int(duration / 0.015))
        for i in range(1, steps + 1):
            if should_stop():
                break
            move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
            time.sleep(duration / steps)
    finally:
        _send(_mouse(up))


def scroll(x: int, y: int, amount: int, horizontal: bool) -> None:
    move(x, y)
    time.sleep(0.03)
    _send(_mouse(MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL, amount * 120))
