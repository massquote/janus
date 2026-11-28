"""Relay that lets a Claude Code session running in WSL use Janus.

WSL (default NAT networking) can't reach Windows' 127.0.0.1:7878, but WSL can start Windows
programs. Claude Code in WSL starts this script with Windows Python as a stdio MCP server; the
script forwards every JSON-RPC message to Janus's HTTP endpoint on the Windows side and writes
the answers back. Standard library only.

Register in WSL (once):
    claude mcp add --scope user janus -- \
        /mnt/c/Windows/py.exe -3 "D:/AI Projects/janus/wsl_bridge.py"

Use the Windows py launcher, not this folder's .venv: the script needs only the standard library,
and the .venv's python.exe points at the Python of the Windows account that made it
(C:\\Users\\<name>\\...). Sessions started under another account (Janus's "Open new Claude
agent", scheduled runs) can't read that folder and fail with "No Python at ...".

If Janus restarts, the relay opens a new MCP session by itself. If Janus isn't running,
each request gets a clear error instead of hanging.
"""

import json
import os
import sys
import threading
import urllib.error
import urllib.request

URL = f"http://127.0.0.1:{os.environ.get('JANUS_PORT', '7878')}/mcp"
TIMEOUT = 900  # seconds; installers and waits can take a while
NOT_RUNNING = ("Janus is not running on Windows. Start it (D:\\AI Projects\\janus\\dist\\Janus"
               "\\Janus.exe), then reconnect with /mcp.")

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never use a proxy
_out_lock = threading.Lock()
_session_lock = threading.Lock()
_session_id: str | None = None
_protocol: str | None = None
_init_msg: dict | None = None


def log(text: str) -> None:
    print(f"[janus-wsl-bridge] {text}", file=sys.stderr, flush=True)


def emit(msg: dict) -> None:
    data = json.dumps(msg, ensure_ascii=False).encode("utf-8") + b"\n"
    with _out_lock:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def error_reply(msg_id, text: str) -> None:
    emit({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32000, "message": text}})


def post(msg: dict) -> tuple[int, dict, list[dict]]:
    """POST one message. Returns (status, headers, messages read from the reply)."""
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if _session_id:
        headers["Mcp-Session-Id"] = _session_id
    if _protocol:
        headers["MCP-Protocol-Version"] = _protocol
    req = urllib.request.Request(URL, data=json.dumps(msg).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        resp = _opener.open(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), []
    with resp:
        hdrs = {k.lower(): v for k, v in resp.headers.items()}
        ctype = hdrs.get("content-type", "")
        out: list[dict] = []
        if resp.status == 202:
            return 202, hdrs, out
        if ctype.startswith("text/event-stream"):
            data_lines: list[str] = []
            for raw in resp:
                line = raw.decode("utf-8").rstrip("\r\n")
                if line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
                elif line == "" and data_lines:
                    out.append(json.loads("\n".join(data_lines)))
                    data_lines = []
            if data_lines:
                out.append(json.loads("\n".join(data_lines)))
        else:
            body = resp.read()
            if body.strip():
                parsed = json.loads(body)
                out.extend(parsed if isinstance(parsed, list) else [parsed])
        return resp.status, hdrs, out


def initialize(msg: dict, forward: bool) -> bool:
    """Run (or re-run) the MCP handshake. Returns True on success."""
    global _session_id, _protocol, _init_msg
    _session_id, _protocol, _init_msg = None, None, msg
    status, hdrs, replies = post(msg)
    if status >= 400:
        raise RuntimeError(f"Janus refused initialize (HTTP {status})")
    _session_id = hdrs.get("mcp-session-id")
    for r in replies:
        if r.get("id") == msg.get("id") and "result" in r:
            _protocol = r["result"].get("protocolVersion")
        if forward:
            emit(r)
    if not forward:  # a silent re-handshake must also send "initialized" itself
        post({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return True


def handle(msg: dict) -> None:
    msg_id = msg.get("id")
    is_request = "method" in msg and msg_id is not None
    try:
        if msg.get("method") == "initialize":
            with _session_lock:
                initialize(msg, forward=True)
            return
        status, _, replies = post(msg)
        if status == 404 and _init_msg is not None:  # Janus restarted: new session, retry once
            log("session expired (Janus restarted?); reconnecting")
            with _session_lock:
                initialize(dict(_init_msg, id="bridge-reinit"), forward=False)
            status, _, replies = post(msg)
        if status >= 400:
            if is_request:
                error_reply(msg_id, f"Janus answered HTTP {status}")
            return
        for r in replies:
            emit(r)
    except (urllib.error.URLError, ConnectionError, OSError):
        if is_request:
            error_reply(msg_id, NOT_RUNNING)
    except Exception as e:  # never let one bad message kill the relay
        log(f"error: {e!r}")
        if is_request:
            error_reply(msg_id, f"Janus WSL bridge error: {e}")


def main() -> None:
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            log(f"ignored a line that is not JSON: {line[:200]}")
            continue
        if msg.get("method") == "initialize" or msg.get("id") is None:
            handle(msg)  # handshake and notifications in order (they are quick)
        else:
            threading.Thread(target=handle, args=(msg,), daemon=True).start()


if __name__ == "__main__":
    main()
