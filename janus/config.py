"""Settings. Everything binds to localhost; nothing is reachable from the network.

Remote access (off by default, see remote.py) also binds only to 127.0.0.1: an SSH reverse tunnel
that Janus starts itself carries the main PC's requests to a second local port.
"""

import os
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("JANUS_PORT", "7878"))
MCP_PATH = "/mcp"

DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Janus"
LOG_DIR = DATA_DIR / "logs"

TOKEN_FILE = DATA_DIR / "token"  # shared secret between the hook and the server
# Bearer token the main PC sends when it controls this PC through the tunnel (remote access).
# Separate from TOKEN: that one never leaves this PC.
REMOTE_TOKEN_FILE = DATA_DIR / "remote_token"

# Global hotkey that cuts every session off.
KILL_KEY = "F10"

# "Open Claude in project ▸" (cube/tray menu): one entry per folder directly inside this WSL folder
# (in AGENT_DISTRO). "~" or "~/..." is the WSL user's home; otherwise give an absolute Linux path.
PROJECTS_DIR = os.environ.get("JANUS_PROJECTS_DIR", "~/projects")

# "Open Claude coordinator (projects)" (same menus, or double-click the cube): a terminal window in
# WSL, in this folder (the projects root unless JANUS_AGENT_DIR is set), running this command.
# Change them with these environment variables.
AGENT_DISTRO = os.environ.get("JANUS_AGENT_DISTRO", "Ubuntu")
AGENT_DIR = os.environ.get("JANUS_AGENT_DIR", PROJECTS_DIR)
AGENT_COMMAND = os.environ.get("JANUS_AGENT_COMMAND", "claude")


def _font_size(raw: str, default: float = 9) -> float:
    try:
        v = float(raw)
    except ValueError:
        return default
    return v if 4 <= v <= 72 else default


def _term_size(raw: str, default: str = "100,26") -> str:
    parts = raw.replace(" ", "").split(",")
    if len(parts) == 2 and all(p.isdigit() and 10 <= int(p) <= 500 for p in parts):
        return f"{int(parts[0])},{int(parts[1])}"
    return default


# The terminal windows those menus open: font size in points (through the "Janus Claude" Windows
# Terminal profile, see agents.ensure_profile) and window size as columns,rows (wt --size).
TERMINAL_FONT_SIZE = _font_size(os.environ.get("JANUS_TERMINAL_FONT_SIZE", "9"))
TERMINAL_SIZE = _term_size(os.environ.get("JANUS_TERMINAL_SIZE", "100,26"))

# The "Janus Reader" Chrome extension (chrome-reader/). Its manifest "key" fixes this ID, and
# only requests from it may use /reader/* (a web page can't fake its Origin header).
READER_EXTENSION_ID = os.environ.get("JANUS_READER_EXTENSION_ID", "bofcgmmidbkjdjgmcpnemfhfiimiampl")

# Settings kept in %LOCALAPPDATA%\Janus\config.json (edit the file; read again on every use).
SETTINGS_FILE = DATA_DIR / "config.json"
DEFAULTS = {
    # The one Chrome profile (its display name, or its folder such as "Profile 3") that every web
    # page Janus opens goes to. Other profiles are refused; if this one is missing, nothing opens.
    "chrome_profile": "junnotarte",
    # Ask the user (a card on top of everything) before a Claude session first sends keyboard or
    # mouse input or changes the window in front. Read once when Janus starts, so turning it off
    # takes a Janus restart (a session can't switch it off for itself mid-task).
    "ask_before_takeover": True,
    # A "Continue" lease ends after this many seconds with no input from that session.
    "takeover_idle_seconds": 120,
    # After "Not now" (or no answer, or Take back control) that session's input is refused for
    # this long without another card.
    "takeover_decline_cooldown_seconds": 60,
    # ---- Remote access: control this PC from Claude Code on another PC (README "Remote PC") ----
    # Switched on and off from the cube menu (Remote access ▸). Janus reads these once at start-up
    # and after that only the menu changes them, so a remote session can't widen its own access
    # by editing this file.
    "remote_access": False,
    # Unattended: while remote access is on, an authenticated remote session gets the keyboard and
    # mouse without the "Continue" card on this screen (nobody is here to click it); the user
    # approves on the main PC instead. Only used for remote requests, never for local sessions.
    "remote_unattended": True,
    # The relay droplet the tunnel goes to, the restricted user there (its shell is nologin, so
    # only ssh -N), its SSH port.
    "remote_host": "159.65.130.184",
    "remote_user": "tunnel",
    "remote_ssh_port": 22,
    # Port on the droplet (its localhost only) that forwards to this PC.
    "remote_port": 7879,
    # Port on this PC (127.0.0.1 only) the tunnel delivers to: only /mcp, only with the remote
    # token. Kept apart from 7878 so the tunnel can't reach /gate or the Chrome extension routes.
    "remote_listen_port": 7880,
    # Private key for the tunnel; empty = %USERPROFILE%\.ssh\janus_tunnel.
    "remote_ssh_key": "",
}


def _fits(value, default) -> bool:
    """Same kind of value as the default (numbers may be whole or not; true/false aren't numbers)."""
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(default, bool) and isinstance(value, bool)
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))


def settings() -> dict:
    """DEFAULTS overlaid with config.json. A missing or unreadable file gives the defaults."""
    import json

    out = dict(DEFAULTS)
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if isinstance(data, dict):
        out.update({k: v for k, v in data.items() if k in DEFAULTS and _fits(v, DEFAULTS[k])})
    return out


def _seconds(key: str, low: float, high: float) -> float:
    try:
        v = float(settings()[key])
    except (TypeError, ValueError):
        v = float(DEFAULTS[key])
    return max(low, min(v, high))


def ask_before_takeover() -> bool:
    """The "ask_before_takeover" setting (Janus reads it once, at start-up)."""
    return bool(settings()["ask_before_takeover"])


def takeover_idle_seconds() -> float:
    """The "takeover_idle_seconds" setting, kept between 10 s and 1 hour."""
    return _seconds("takeover_idle_seconds", 10, 3600)


def takeover_decline_cooldown() -> float:
    """The "takeover_decline_cooldown_seconds" setting, kept between 5 s and 1 hour."""
    return _seconds("takeover_decline_cooldown_seconds", 5, 3600)


def chrome_profile() -> str:
    """The Chrome profile every page opens in (the "chrome_profile" setting)."""
    return settings()["chrome_profile"].strip()


def remote_guide_path(frozen: bool | None = None, bundle: str | None = None) -> Path:
    """docs/janus-remote.html ("How to use Janus Remote"): in the repo when running from source,
    in PyInstaller's bundle folder (sys._MEIPASS, where janus.spec puts docs/) when frozen."""
    import sys

    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        base = Path(bundle or getattr(sys, "_MEIPASS", "") or Path(sys.executable).parent)
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "docs" / "janus-remote.html"


def save_settings(**values) -> None:
    """Write some settings into config.json, keeping everything else in it (menu toggles)."""
    import json

    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data.update(values)
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)


def get_remote_token(renew: bool = False) -> str:
    """Read the remote-access bearer token, creating it on first use (or a new one with renew)."""
    import secrets

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if renew or not REMOTE_TOKEN_FILE.exists() or not REMOTE_TOKEN_FILE.read_text(
            encoding="utf-8").strip():
        REMOTE_TOKEN_FILE.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return REMOTE_TOKEN_FILE.read_text(encoding="utf-8").strip()


def get_token() -> str:
    """Read the gate token, creating it on first run."""
    import secrets

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return TOKEN_FILE.read_text(encoding="utf-8").strip()
