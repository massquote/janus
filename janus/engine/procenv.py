"""Start child processes the way Windows would, not with Janus's packaged environment.

In the packaged Janus.exe, PyInstaller puts its own folders first on PATH, points Qt at its
plugins and changes the DLL search path. Programs Janus starts would inherit all of that
(a Qt app could load the wrong Qt). Every launch goes through here.
"""

import ctypes
import os
import subprocess
import sys
import threading

FROZEN = getattr(sys, "frozen", False)
_APP_DIR = os.path.dirname(sys.executable) if FROZEN else ""
_PYI_VARS = {"QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH",
             "PYSIDE6_OPTION_PYTHON_ENUM"}
_lock = threading.Lock()


def clean_env() -> dict:
    env = dict(os.environ)
    if not FROZEN:
        return env
    for k in list(env):
        if k.startswith(("_PYI_", "_MEI")) or k.upper() in _PYI_VARS:
            env.pop(k)
    for k in [k for k in env if k.upper() == "PATH"]:
        env[k] = os.pathsep.join(
            p for p in env[k].split(os.pathsep) if p and not p.lower().startswith(_APP_DIR.lower())
        )
    return env


def popen(args, **kw) -> subprocess.Popen:
    kw.setdefault("env", clean_env())
    if not FROZEN:
        return subprocess.Popen(args, **kw)
    with _lock:  # the DLL search path is inherited at CreateProcess time
        k32 = ctypes.windll.kernel32
        k32.SetDllDirectoryW(None)
        try:
            return subprocess.Popen(args, **kw)
        finally:
            k32.SetDllDirectoryW(getattr(sys, "_MEIPASS", _APP_DIR))


def shell_open(target: str) -> None:
    """Open a file, folder, URL or settings page as if the user double-clicked it. Web pages and
    HTML files are the exception: they open in the chosen Chrome profile (chrome.open_page, the
    chrome_profile setting), because Windows would give them to whichever profile was used last."""
    from . import chrome

    if chrome.is_web(target):
        chrome.open_page(target)
        return
    if FROZEN:
        popen(["explorer.exe", target])  # the running shell opens it with its own environment
    else:
        os.startfile(target)
