"""Remote access: Claude Code on the user's main PC controls THIS PC through an SSH reverse tunnel.

    main PC (WSL)                     droplet                         this PC
    remote_bridge.py ── ssh -L ──▶ localhost:7879 ◀── ssh -R ── Janus (127.0.0.1:7880, /mcp only)

Nothing listens on a public interface: the droplet's sshd binds the forward to its own localhost,
and Janus binds 127.0.0.1 only. Janus starts and supervises the `ssh -R` itself (Tunnel) while the
cube menu's "Remote access" switch is on.

Requests that come in through the tunnel arrive on their own port (remote_listen_port), never on
7878. RemoteGate (ASGI middleware) lets that port reach only /mcp, only with
`Authorization: Bearer <remote token>`, and only while remote access is on. It marks those requests
as remote (a context variable the tools read through is_remote()), so:
  - they don't need the hook's ticket (there is no hook on this PC for them; Claude Code's own
    permission check on the main PC and the bearer token stand in for it);
  - keyboard/mouse takeover is pre-approved while "unattended" is on (nobody is here to click
    Continue), and asked on this screen as usual while it is off;
  - every call is logged with remote=true, and the screen shows "Janus Remote is controlling
    this PC".
The local port (7878) is unchanged: local sessions work exactly as before, and nothing from the
tunnel can reach /gate or the Chrome extension routes.
"""

import contextvars
import hmac
import json
import logging
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import audit, config

log = logging.getLogger("janus.remote")

REMOTE_SESSION = "remote"         # the session id every remote call uses (one remote driver)
REMOTE_PROJECT = "remote (main PC)"
ACTIVE_SECONDS = 60.0             # the banner stays this long after the last remote call
STABLE_SECONDS = 60.0             # a tunnel up this long resets the backoff
BACKOFF_MAX = 60.0
SSH_EXE = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
PLACEHOLDER_HOST = "YOUR-DROPLET-IP-OR-NAME"  # refused, in case it is put back

# ------------------------------------------------------------------ request marking
_remote: contextvars.ContextVar[bool] = contextvars.ContextVar("janus_remote", default=False)


def is_remote() -> bool:
    """True while handling a request that came in through the tunnel (and passed the token check).
    The MCP SDK carries the HTTP request's context variables into the tool's thread."""
    return _remote.get()


def bearer_ok(header: str | None, token: str) -> bool:
    """`Authorization: Bearer <token>`, compared in constant time. An empty token never matches."""
    if not header or not token:
        return False
    scheme, _, value = header.strip().partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(value.strip().encode("utf-8"), token.encode("utf-8"))


class RemoteGate:
    """ASGI middleware in front of the MCP app. Connections on `remote_port` (the tunnel's end)
    may only reach `path`, need the bearer token and remote access switched on; they are marked
    remote. Connections on any other port pass through untouched."""

    def __init__(self, app, access: "RemoteAccess", remote_port: int, path: str = "/mcp") -> None:
        self.app, self.access, self.remote_port, self.path = app, access, remote_port, path

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        server = scope.get("server") or (None, None)
        if server[1] != self.remote_port:
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}
        refusal = self.access.check_request(scope.get("path", ""), headers.get("authorization"),
                                            self.path)
        if refusal is not None:
            status, text = refusal
            await _reply(send, status, text, bearer=status == 401)
            return
        reset = _remote.set(True)
        try:
            self.access.touch()
            await self.app(scope, receive, send)
        finally:
            _remote.reset(reset)


async def _reply(send, status: int, text: str, bearer: bool = False) -> None:
    body = json.dumps({"error": text}).encode("utf-8")
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if bearer:
        headers.append((b"www-authenticate", b'Bearer realm="janus-remote"'))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


# ------------------------------------------------------------------ the ssh -R tunnel
@dataclass(frozen=True)
class TunnelOptions:
    host: str
    user: str = "tunnel"
    ssh_port: int = 22
    remote_port: int = 7879      # on the droplet (its localhost)
    local_port: int = 7880       # Janus's tunnel-only listener on this PC
    key: str = ""
    ssh: str = str(SSH_EXE)

    @classmethod
    def from_settings(cls, s: dict, local_port: int) -> "TunnelOptions":
        key = str(s.get("remote_ssh_key") or "").strip() or default_key()
        return cls(host=str(s["remote_host"]).strip(), user=str(s["remote_user"]).strip(),
                   ssh_port=int(s["remote_ssh_port"]), remote_port=int(s["remote_port"]),
                   local_port=int(local_port), key=key)

    def problem(self) -> str:
        """Why these options can't work, in plain words ("" = fine)."""
        if not self.host or self.host == PLACEHOLDER_HOST:
            return f"Set remote_host in {config.SETTINGS_FILE} to your droplet's address."
        if not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]+", self.host):
            return f"remote_host {self.host!r} doesn't look like a host name or IP address."
        if not re.fullmatch(r"[A-Za-z0-9._\-]+", self.user or ""):
            return f"remote_user {self.user!r} is not a valid user name."
        for name, port in (("remote_ssh_port", self.ssh_port), ("remote_port", self.remote_port),
                           ("remote_listen_port", self.local_port)):
            if not 1 <= port <= 65535:
                return f"{name} {port} is not a port number."
        return ""


def default_key() -> str:
    return str(Path(os.environ.get("USERPROFILE", Path.home())) / ".ssh" / "janus_tunnel")


def build_command(o: TunnelOptions) -> list[str]:
    """The ssh command line for the reverse tunnel. -v only so the log shows when the forward is up
    ("remote forward success"); BatchMode means it never waits for a password or a host-key
    question (accept the host key once by hand, see README)."""
    return [
        o.ssh, "-N", "-T", "-v",
        "-o", "BatchMode=yes",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-o", "ConnectTimeout=20",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "IdentitiesOnly=yes",
        "-i", o.key,
        "-p", str(o.ssh_port),
        "-R", f"localhost:{o.remote_port}:127.0.0.1:{o.local_port}",
        f"{o.user}@{o.host}",
    ]


def backoff_delay(failures: int) -> float:
    """Seconds to wait before reconnect attempt number `failures` (1, 2, 4, ... capped at 60)."""
    if failures <= 0:
        return 1.0
    return float(min(BACKOFF_MAX, 2 ** (failures - 1)))


_FATAL_HINTS = (
    ("permission denied", ("The droplet refused the key (Permission denied). Check "
                           "authorized_keys for the tunnel user and remote_ssh_key.")),
    ("host key verification failed", ("The droplet's host key isn't trusted yet (or changed). "
                                      "Connect once by hand to accept it (README, Remote PC).")),
    ("remote port forwarding failed", ("The droplet refused the port forward (port in use, or "
                                       "permitlisten doesn't allow it).")),
    ("no such file", "The SSH key file was not found."),
    ("could not resolve hostname", "The droplet's name could not be resolved."),
    ("connection refused", "The droplet refused the SSH connection."),
    ("connection timed out", "The droplet didn't answer (connection timed out)."),
    ("network is unreachable", "No network."),
)


_HINT_TEXTS = frozenset(text for _, text in _FATAL_HINTS)
# ssh -v chatter that isn't a reason for anything.
_NOISE = ("debug", "openssh_", "authenticated to", "transferred:", "bytes per second",
          "warning: permanently added")
# Problems that won't fix themselves: shown as "error" (Janus still retries, slowly).
_FATAL_TEXTS = frozenset(text for _, text in _FATAL_HINTS[:5])


def explain(line: str) -> str:
    """A plain-words reason for one line of ssh's stderr, or "" for noise."""
    low = line.lower()
    for needle, text in _FATAL_HINTS:
        if needle in low:
            return text
    return ""


class Tunnel:
    """Runs `ssh -R` and keeps it running: restarts with backoff when it drops, until stop().

    state: off | connecting | connected | reconnecting | error. `detail` says why.
    popen / wait / clock are replaceable for tests (no network)."""

    def __init__(self, on_change=lambda: None, popen=None, wait=None, clock=None) -> None:
        self.on_change = on_change
        self._popen = popen or _popen_hidden
        self._wait = wait  # wait(seconds) -> True if stop was asked meanwhile
        self._clock = clock or time.monotonic
        self.state = "off"
        self.detail = ""
        self.failures = 0
        self.connected_since = 0.0
        self.last_command: list[str] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc = None

    def _set(self, state: str, detail: str = "") -> None:
        changed = (state, detail) != (self.state, self.detail)
        self.state, self.detail = state, detail
        if changed:
            log.info("tunnel %s %s", state, detail)
            try:
                self.on_change()
            except Exception:
                log.exception("tunnel on_change failed")

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, opts: TunnelOptions) -> None:
        with self._lock:
            if self.running():
                return
            self._stop = threading.Event()
            self.failures = 0
            self._thread = threading.Thread(target=self._run, args=(opts, self._stop),
                                            name="janus-tunnel", daemon=True)
            self._thread.start()

    def stop(self, wait: float = 5.0) -> None:
        with self._lock:
            self._stop.set()
            proc, thread = self._proc, self._thread
        _kill(proc)
        if thread is not None and thread is not threading.current_thread():
            thread.join(wait)
        self._set("off")

    def _sleep(self, seconds: float, stop: threading.Event) -> bool:
        if self._wait is not None:
            return self._wait(seconds) or stop.is_set()
        return stop.wait(seconds)

    def _run(self, opts: TunnelOptions, stop: threading.Event) -> None:
        problem = opts.problem()
        if problem:
            self._set("error", problem)
            audit.record("remote_tunnel", state="error", detail=problem)
            return
        while not stop.is_set():
            cmd = build_command(opts)
            self.last_command = cmd
            self._set("connecting" if self.failures == 0 else "reconnecting",
                      f"{opts.user}@{opts.host}")
            started = self._clock()
            connected, reason = False, ""
            try:
                proc = self._popen(cmd)
            except OSError as e:
                reason = (f"Could not start {opts.ssh} ({e.strerror or e}). Install the Windows "
                          "OpenSSH Client (Settings → System → Optional features).")
                proc = None
            if proc is not None:
                with self._lock:
                    self._proc = proc
                if stop.is_set():
                    _kill(proc)
                for raw in proc.stderr:
                    if isinstance(raw, bytes):
                        raw = raw.decode("utf-8", "replace")
                    line = raw.strip()
                    low = line.lower()
                    if "remote forward success" in low and not connected:
                        connected = True
                        self.connected_since = time.time()
                        self._set("connected", f"{opts.user}@{opts.host}, droplet port "
                                               f"{opts.remote_port}")
                        audit.record("remote_tunnel", state="connected", host=opts.host)
                    elif line and not low.startswith(_NOISE):
                        hint = explain(line)
                        if hint:
                            reason = hint
                        elif reason not in _HINT_TEXTS:
                            reason = line[:200]  # the latest line ssh couldn't be explained by
                proc.wait()
                with self._lock:
                    self._proc = None
            if stop.is_set():
                break
            up = self._clock() - started
            self.failures = 1 if connected and up >= STABLE_SECONDS else self.failures + 1
            delay = backoff_delay(self.failures)
            why = reason or ("the connection dropped" if connected else "ssh exited")
            audit.record("remote_tunnel", state="dropped", reason=why, retry_in=delay)
            fatal = proc is None or (not connected and reason in _FATAL_TEXTS)
            self._set("error" if fatal else "reconnecting",
                      f"{why} Retrying in {int(delay)} s.")
            if self._sleep(delay, stop):
                break
        self.connected_since = 0.0


def _popen_hidden(cmd: list[str]):
    """Start ssh.exe without a console window, tied to Janus so it never outlives it."""
    from .engine import procenv

    proc = procenv.popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _tie_to_janus(proc)
    return proc


_job = None


def _tie_to_janus(proc) -> None:
    """Put the child in a job object that is closed (killing it) when Janus exits or crashes,
    so an orphaned ssh.exe never keeps the droplet's port taken. Best effort."""
    global _job
    try:
        import win32api
        import win32con
        import win32job

        if _job is None:
            job = win32job.CreateJobObject(None, "")
            info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
            info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
            _job = job
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
                                      False, proc.pid)
        win32job.AssignProcessToJobObject(_job, handle)
    except Exception:
        log.debug("could not tie ssh.exe to Janus's job object", exc_info=True)


def _kill(proc) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
    except OSError:
        log.debug("could not stop ssh.exe", exc_info=True)


# ------------------------------------------------------------------ state shared with the menus
class RemoteAccess:
    """Remote access switch, unattended switch, token, tunnel and "is a remote client acting".

    enabled / unattended are read from config.json once (at start-up) and afterwards changed only
    from the menu (set_enabled / set_unattended), which also saves them."""

    def __init__(self, hub=None, listen_port: int | None = None, tunnel: Tunnel | None = None,
                 settings: dict | None = None) -> None:
        s = settings if settings is not None else config.settings()
        self.hub = hub
        self.enabled = bool(s["remote_access"])
        self.unattended = bool(s["remote_unattended"])
        self.listen_port = int(listen_port or s["remote_listen_port"])
        self.listening = False        # set by server.run once the port is bound
        self.listen_error = ""
        self.token = config.get_remote_token()
        self.tunnel = tunnel or Tunnel(on_change=self._changed)
        self.last_call = 0.0
        self.paused = False           # F10: tunnel down until Resume
        # "Take back control" ended the remote session's keyboard/mouse lease: no remote input
        # until someone at this PC re-enables it from the menu (allow_again, or a switch).
        self.taken_back = False

    # ----- requests (server thread) -----
    def check_request(self, path: str, authorization: str | None, mcp_path: str = "/mcp"):
        """None if a tunnel request may go on, else (HTTP status, reason)."""
        if not self.enabled:
            return 403, "Remote access is switched off on this PC (cube menu → Remote access)."
        if path.rstrip("/") != mcp_path.rstrip("/"):
            return 404, "Only /mcp is reachable through the tunnel."
        if not bearer_ok(authorization, self.token):
            audit.record("remote_refused", reason="bad or missing token", path=path)
            return 401, "Missing or wrong remote-access token."
        return None

    def touch(self) -> None:
        self.last_call = time.time()

    def active(self) -> bool:
        """A remote client is acting: a call in the last minute, or it holds the keyboard/mouse."""
        if not self.enabled:
            return False
        if time.time() - self.last_call < ACTIVE_SECONDS:
            return True
        hub = self.hub
        return bool(hub is not None and getattr(hub, "lease_session", None) == REMOTE_SESSION)

    def unattended_now(self) -> bool:
        """Pre-approve remote takeovers? Only while remote access itself is on."""
        return self.enabled and self.unattended

    # ----- switches (Qt thread) -----
    def set_taken_back(self) -> None:
        if not self.taken_back:
            self.taken_back = True
            audit.record("remote_taken_back")
        self._changed()

    def allow_again(self) -> None:
        """Menu: "Allow remote control again" after Take back control."""
        if self.taken_back:
            self.taken_back = False
            audit.record("remote_allowed_again")
        hub = self.hub
        if hub is not None:
            hub.declined.pop(REMOTE_SESSION, None)
        self._changed()

    def set_enabled(self, on: bool) -> None:
        on = bool(on)
        self.enabled = on
        config.save_settings(remote_access=on)
        if on:
            self.allow_again()
        audit.record("remote_access", enabled=on, unattended=self.unattended)
        if on:
            self.start_tunnel()
        else:
            self.tunnel.stop()
            self._end_remote_lease("remote access switched off")
        self._changed()

    def set_unattended(self, on: bool) -> None:
        self.unattended = bool(on)
        config.save_settings(remote_unattended=self.unattended)
        audit.record("remote_unattended", enabled=self.unattended)
        self.allow_again()  # a deliberate choice at this PC also re-enables remote control
        self._changed()

    def renew_token(self) -> str:
        self.token = config.get_remote_token(renew=True)
        audit.record("remote_token_renewed")
        return self.token

    def start_tunnel(self) -> None:
        if not self.enabled or self.paused:
            return
        opts = TunnelOptions.from_settings(config.settings(), self.listen_port)
        if not self.listening:
            self.tunnel._set("error", self.listen_error or
                             f"Janus is not listening on 127.0.0.1:{self.listen_port}.")
            return
        self.tunnel.start(opts)

    def on_kill(self) -> None:
        """F10: drop the tunnel (and with it the remote session) until Resume."""
        self.paused = True
        if self.tunnel.running():
            audit.record("remote_tunnel", state="stopped", reason="F10")
        self.tunnel.stop(wait=0.5)

    def on_resume(self) -> None:
        self.paused = False
        if self.enabled:
            self.start_tunnel()

    def shutdown(self) -> None:
        self.tunnel.stop(wait=2.0)

    def _end_remote_lease(self, why: str) -> None:
        hub = self.hub
        if hub is not None and getattr(hub, "lease_session", None) == REMOTE_SESSION:
            hub.take_back()

    def _changed(self) -> None:
        hub = self.hub
        if hub is not None:
            hub.changed.emit()

    # ----- words for the menu and the tooltip -----
    def status_line(self) -> str:
        if not self.enabled:
            return "Remote access is off"
        if self.paused:
            return "Remote access: stopped by F10 (Resume to reconnect)"
        t = self.tunnel
        words = {"connected": "connected", "connecting": "connecting…",
                 "reconnecting": "reconnecting…", "error": "error", "off": "not running"}
        line = f"Tunnel: {words.get(t.state, t.state)}"
        if t.detail:
            line += f" ({t.detail})"
        if self.taken_back:
            line += " · keyboard/mouse taken back (Allow remote control again)"
        return line

