"""F10 global kill switch.

Runs on its own thread with its own Win32 message loop, so it fires whatever
app is focused and can't be blocked by a stuck action.
"""

import ctypes
import logging
import threading
from ctypes import wintypes

user32 = ctypes.windll.user32
log = logging.getLogger("janus.killswitch")

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
VK_F10 = 0x79
HOTKEY_ID = 0x6D0D


def start(hub) -> threading.Thread:
    def loop() -> None:
        if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_NOREPEAT, VK_F10):
            log.error("Could not register F10 (another app owns it). Use the cube menu to stop.")
            hub.notify.emit(
                "F10 unavailable",
                "Another app has claimed F10. Use the cube's right-click menu to stop the AI agent.",
            )
            return
        log.info("F10 kill switch armed")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                log.warning("F10 pressed: cutting the AI agent off")
                hub.kill("F10")
        user32.UnregisterHotKey(None, HOTKEY_ID)

    t = threading.Thread(target=loop, name="janus-f10", daemon=True)
    t.start()
    return t
