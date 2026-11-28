"""Web pages open in Google Chrome, in one chosen profile, nothing else.

The profile is the "chrome_profile" setting (config.json, default "junnotarte"), matched by its
display name or its folder. Windows' default handler (explorer.exe <url>, os.startfile) gives a
link to whichever Chrome profile was used last, so every web page or HTML file Janus opens (the
launch_app and open_path tools, menu links) goes through open_page(), which starts Chrome with
--profile-directory=<that profile's folder>. If that profile can't be found, nothing is opened:
never another profile.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from .. import config
from . import procenv

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
WEB_FILES = (".html", ".htm")


class ProfileNotFound(RuntimeError):
    pass


def profile_dir(name: str, local_state: Path | None = None) -> str | None:
    """Chrome's folder ("Profile 10") for a profile name ("junnotarte") or folder, read from Chrome's
    Local State each time so a renumbered folder still works. None when there is no such profile."""
    if not name:
        return None
    if local_state is None:
        local_state = (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Google" / "Chrome"
                       / "User Data" / "Local State")
    try:
        cache = json.loads(local_state.read_text(encoding="utf-8"))["profile"]["info_cache"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for folder, info in cache.items():
        if name in (folder, info.get("name")):
            return folder
    return None


def is_web(target: str) -> bool:
    """A web address, or an HTML file: something a browser would open."""
    t = str(target).strip().lower()
    if t.startswith(("http://", "https://")):
        return True
    return t.endswith(WEB_FILES) and (t.startswith("file:") or os.path.isfile(str(target).strip()))


def is_chrome(exe: str) -> bool:
    return os.path.basename(str(exe)).lower() == "chrome.exe"


def _chrome_exe(chrome: str) -> str:
    return chrome if os.path.isfile(chrome) else (shutil.which("chrome") or chrome)


def open_page(target: str, *, app: bool = False, profile: str | None = None,
              chrome: str = CHROME) -> str:
    """Open a web address or HTML file in Chrome's `profile` (default: the chrome_profile
    setting); returns the profile folder. app=True opens it in its own window without tabs or
    address bar. Raises ProfileNotFound instead of falling back to another profile."""
    profile = config.chrome_profile() if profile is None else profile
    folder = profile_dir(profile)
    if not folder:
        raise ProfileNotFound(f'Chrome profile "{profile}" not found, so {target} was not opened '
                              "(Janus never opens pages in another profile)")
    page = f"--app={target}" if app else str(target)
    procenv.popen([_chrome_exe(chrome), f"--profile-directory={folder}", page])
    return folder


_PROFILE_FLAG = re.compile(r'--profile-directory=(?:"([^"]*)"|(\S+))')


def with_profile(args: str, profile: str | None = None) -> str:
    """Command-line arguments for chrome.exe with the chosen profile's flag added when missing.
    Raises when the arguments ask for another profile."""
    profile = config.chrome_profile() if profile is None else profile
    folder = profile_dir(profile)
    if not folder:
        raise ProfileNotFound(f'Chrome profile "{profile}" not found; Chrome is only started in that profile')
    m = _PROFILE_FLAG.search(args or "")
    if m:
        asked = m.group(1) or m.group(2)
        if asked != folder:
            raise ProfileNotFound(f'Chrome is only started in the "{profile}" profile ({folder}), '
                                  f'not "{asked}" (the chrome_profile setting)')
        return args
    return f'--profile-directory="{folder}" {args or ""}'.strip()


def window_profile(hwnd: int) -> str:
    """The profile label Chrome shows for a window, e.g. "junnotarte" or "Sam (Work)": the end of
    its BrowserRootView's accessible name ("<title> - junnotarte"). "" when it can't be read.
    UI Automation: call from a worker thread only, never Qt's."""
    from pywinauto.uia_element_info import UIAElementInfo

    from . import see

    see._com()
    try:
        with see._lock:
            for child in UIAElementInfo(hwnd).children():
                if child.class_name == "BrowserRootView":
                    return (child.name or "").rsplit(" - ", 1)[-1]
    except Exception:  # noqa: BLE001 - a window that closed or isn't Chrome: unknown profile
        return ""
    return ""


def in_profile(hwnd: int, profile: str | None = None) -> bool:
    """True when the Chrome window `hwnd` belongs to `profile` (default: the chrome_profile setting)."""
    profile = config.chrome_profile() if profile is None else profile
    label = window_profile(hwnd)
    return bool(label) and (label == profile or label.endswith(f"({profile})"))
