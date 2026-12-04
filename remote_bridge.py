"""Relay for Claude Code on the MAIN PC to use Janus on a REMOTE PC (README, "Remote PC").

Runs in WSL with Linux python3 as a stdio MCP server, like wsl_bridge.py, but:
  - talks to http://127.0.0.1:<JANUS_REMOTE_LOCAL_PORT>/mcp (default 7879), the local end of an
    `ssh -L` forward to the droplet, where the remote PC's reverse tunnel arrives;
  - starts that `ssh -L` itself when nothing is listening on the port yet (and again if it drops),
    and stops it when Claude Code closes the relay;
  - sends `Authorization: Bearer <remote token>` (the token from the remote PC's Janus menu).
Standard library only. It reuses wsl_bridge.py's relay (same folder).

Register in WSL (once):
    claude mcp add --scope user janus-remote -- python3 "/mnt/d/AI Projects/janus/remote_bridge.py"

Settings (environment variables):
    JANUS_REMOTE_HOST        droplet address (default 159.65.130.184; empty = only use a
                             forward that is already running)
    JANUS_REMOTE_USER        droplet user for the forward (default tunnel)
    JANUS_REMOTE_SSH_PORT    droplet SSH port (default 22)
    JANUS_REMOTE_KEY         private key (default ~/.ssh/janus_tunnel)
    JANUS_REMOTE_PORT        port on the droplet's localhost the remote PC listens on (default 7879)
    JANUS_REMOTE_LOCAL_PORT  local port of the forward on this PC (default 7879)
    JANUS_REMOTE_TOKEN_FILE  file with the remote token (default ~/.config/janus/remote_token)
    JANUS_REMOTE_TOKEN       the token itself (overrides the file; avoid: it ends up in ~/.claude.json)
"""

import atexit
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wsl_bridge  # (the relay itself)

HOST = os.environ.get("JANUS_REMOTE_HOST", "159.65.130.184").strip()  # the relay droplet
USER = os.environ.get("JANUS_REMOTE_USER", "tunnel").strip()
SSH_PORT = os.environ.get("JANUS_REMOTE_SSH_PORT", "22").strip()
KEY = os.path.expanduser(os.environ.get("JANUS_REMOTE_KEY", "~/.ssh/janus_tunnel"))
REMOTE_PORT = int(os.environ.get("JANUS_REMOTE_PORT", "7879"))
LOCAL_PORT = int(os.environ.get("JANUS_REMOTE_LOCAL_PORT", "7879"))
TOKEN_FILE = Path(os.path.expanduser(
    os.environ.get("JANUS_REMOTE_TOKEN_FILE", "~/.config/janus/remote_token")))
URL = f"http://127.0.0.1:{LOCAL_PORT}/mcp"
UP_WAIT = 20.0  # seconds to wait for a new forward to start listening

NOT_REACHABLE = (
    "The remote PC's Janus can't be reached. Check: Janus runs on the remote PC with Remote "
    "access switched on (cube menu → Remote access shows 'Tunnel: connected'), the remote PC is "
    "awake and online, and the droplet is up. Then reconnect the MCP server (in Claude Code: /mcp)."
)

_tunnel_lock = threading.Lock()
_tunnel: subprocess.Popen | None = None


def log(text: str) -> None:
    print(f"[janus-remote-bridge] {text}", file=sys.stderr, flush=True)


def read_token() -> str:
    tok = os.environ.get("JANUS_REMOTE_TOKEN", "").strip()
    if tok:
        return tok
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def forward_command() -> list[str]:
    """ssh -L from this PC to the droplet: 127.0.0.1:LOCAL_PORT -> droplet's localhost:REMOTE_PORT."""
    return [
        shutil.which("ssh") or "ssh", "-N", "-T",
        "-o", "BatchMode=yes",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-o", "ConnectTimeout=20",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "IdentitiesOnly=yes",
        "-i", KEY,
        "-p", SSH_PORT,
        "-L", f"127.0.0.1:{LOCAL_PORT}:localhost:{REMOTE_PORT}",
        f"{USER}@{HOST}",
    ]


def listening(port: int = LOCAL_PORT) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_forward() -> bool:
    """Make sure something listens on LOCAL_PORT, starting our own `ssh -L` if needed."""
    global _tunnel
    with _tunnel_lock:
        if listening():
            return True
        if not HOST:
            log(f"nothing listens on port {LOCAL_PORT} and JANUS_REMOTE_HOST is not set")
            return False
        if _tunnel is not None and _tunnel.poll() is None:
            _tunnel.terminate()
        log(f"starting ssh -L {LOCAL_PORT} -> {USER}@{HOST} localhost:{REMOTE_PORT}")
        try:
            _tunnel = subprocess.Popen(forward_command(), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=sys.stderr)
        except OSError as e:
            log(f"could not start ssh: {e}")
            return False
        end = time.time() + UP_WAIT
        while time.time() < end:
            if listening():
                return True
            if _tunnel.poll() is not None:
                log(f"ssh -L exited with code {_tunnel.returncode} (see the lines above)")
                return False
            time.sleep(0.25)
        log("ssh -L did not start listening in time")
        return False


def _stop_forward() -> None:
    if _tunnel is not None and _tunnel.poll() is None:
        _tunnel.terminate()


_relay_post = wsl_bridge.post


def post(msg: dict):
    """wsl_bridge.post; when the connection is refused (no forward yet, or it dropped) it brings
    the forward up and tries once more. Clear words for a refused token. (No probe before every
    request: each probe would open a connection all the way to the remote PC.)"""
    try:
        status, hdrs, out = _relay_post(msg)
    except (urllib.error.URLError, ConnectionError, OSError):
        if not ensure_forward():
            raise
        status, hdrs, out = _relay_post(msg)
    if status == 401:
        raise RuntimeError(f"the remote PC refused the token (HTTP 401). Copy it again from the "
                           f"remote Janus menu (Remote access → Copy remote token) into {TOKEN_FILE}.")
    if status == 403:
        raise RuntimeError("remote access is switched off on the remote PC (HTTP 403). Switch it "
                           "on there: cube menu → Remote access.")
    return status, hdrs, out


def main() -> None:
    token = read_token()
    if not token:
        log(f"no remote token: put it in {TOKEN_FILE} (chmod 600) or set JANUS_REMOTE_TOKEN")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never use a proxy
    opener.addheaders = [("Authorization", f"Bearer {token}")]
    wsl_bridge._opener = opener
    wsl_bridge.URL = URL
    wsl_bridge.NOT_RUNNING = NOT_REACHABLE
    wsl_bridge.post = post
    atexit.register(_stop_forward)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so atexit stops our ssh -L
    wsl_bridge.main()


if __name__ == "__main__":
    main()
