"""Low-level input helpers (Win32 via ctypes)."""

import ctypes

user32 = ctypes.windll.user32

KEYEVENTF_KEYUP = 0x0002
_MODIFIERS = {
    0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0x5B: "lwin", 0x5C: "rwin",
}
_MOUSE = {  # virtual key -> mouse_event "up" flag
    0x01: 0x0004,  # left
    0x02: 0x0010,  # right
    0x04: 0x0040,  # middle
}


def _down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def release_all() -> list[str]:
    """Let go of any modifier key or mouse button that is still held down.

    Used by the kill switch so an interrupted action never leaves Ctrl or a
    mouse button stuck. Only releases what is actually pressed.
    """
    released = []
    for vk, name in _MODIFIERS.items():
        if _down(vk):
            user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            released.append(name)
    for vk, flag in _MOUSE.items():
        if _down(vk):
            user32.mouse_event(flag, 0, 0, 0, 0)
            released.append(f"mouse{vk}")
    return released
