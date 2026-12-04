"""Remote access: token check, the tunnel-only listener, remote calls in the Hub, and the ssh tunnel
supervisor (command line, backoff, states). No network beyond 127.0.0.1, no real ssh, no desktop
input, no card on screen.

    uv run pytest tests/remote_test.py
    (from WSL: ./.venv/Scripts/python.exe -m pytest tests/remote_test.py)
"""
import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

from janus import audit, config, remote, state
from janus.state import GateError

TOKEN = "t0ken-for-tests-" + "x" * 27


@pytest.fixture
def events(monkeypatch):
    got = []
    monkeypatch.setattr(audit, "record", lambda event, /, **kw: got.append((event, kw)))
    return got


@pytest.fixture(autouse=True)
def tmp_config(tmp_path, monkeypatch):
    """Keep tests away from the real %LOCALAPPDATA%\\Janus (config.json and the token file)."""
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "REMOTE_TOKEN_FILE", tmp_path / "remote_token")
    (tmp_path / "remote_token").write_text(TOKEN, encoding="utf-8")
    return tmp_path


class FakeTunnel:
    def __init__(self):
        self.state, self.detail, self.started, self.stopped = "off", "", [], 0

    def start(self, opts):
        self.started.append(opts)
        self.state = "connecting"

    def stop(self, wait=5.0):
        self.stopped += 1
        self.state = "off"

    def running(self):
        return self.state != "off"

    def _set(self, st, detail=""):
        self.state, self.detail = st, detail


def make_access(hub=None, enabled=True, unattended=True, port=7880):
    s = dict(config.DEFAULTS, remote_access=enabled, remote_unattended=unattended,
             remote_host="203.0.113.10")
    ra = remote.RemoteAccess(hub, listen_port=port, tunnel=FakeTunnel(), settings=s)
    ra.listening = True
    return ra


@pytest.fixture
def hub(events):
    h = state.Hub()
    h.foreground_title = lambda: "Fake window"
    h.attention = lambda: None
    h.remote = make_access(h)
    return h


# ================================================================ token check
@pytest.mark.parametrize("header,ok", [
    (f"Bearer {TOKEN}", True),
    (f"bearer {TOKEN}", True),
    (f"  Bearer   {TOKEN}  ", True),
    (f"Bearer {TOKEN}x", False),
    (f"Bearer {TOKEN[:-1]}", False),
    (f"Basic {TOKEN}", False),
    (TOKEN, False),
    ("Bearer ", False),
    ("", False),
    (None, False),
    ("Bearer ünïcode", False),
])
def test_bearer_ok(header, ok):
    assert remote.bearer_ok(header, TOKEN) is ok


def test_empty_token_never_matches():
    assert not remote.bearer_ok("Bearer ", "")
    assert not remote.bearer_ok("Bearer x", "")


def test_check_request_order(events):
    ra = make_access(enabled=False)
    assert ra.check_request("/mcp", f"Bearer {TOKEN}")[0] == 403  # off wins, token or not
    ra.enabled = True
    assert ra.check_request("/gate", f"Bearer {TOKEN}")[0] == 404  # only /mcp via the tunnel
    assert ra.check_request("/reader/speak", f"Bearer {TOKEN}")[0] == 404
    assert ra.check_request("/mcp", "Bearer nope")[0] == 401
    assert ra.check_request("/mcp", None)[0] == 401
    assert ra.check_request("/mcp", f"Bearer {TOKEN}") is None
    assert ra.check_request("/mcp/", f"Bearer {TOKEN}") is None
    assert ("remote_refused", {"reason": "bad or missing token", "path": "/mcp"}) in events


def test_remote_token_is_created_and_renewed(tmp_config):
    (tmp_config / "remote_token").unlink()
    first = config.get_remote_token()
    assert len(first) >= 40 and first == config.get_remote_token()
    assert config.get_remote_token(renew=True) != first
    assert config.REMOTE_TOKEN_FILE != config.TOKEN_FILE


# ================================================================ the ASGI gate
def _asgi_call(gate, port, path="/mcp", auth=None):
    """Run one request through RemoteGate; returns (status, saw_remote) where saw_remote is what
    is_remote() said inside the wrapped app (None if the app wasn't reached)."""
    import anyio

    seen = {}

    async def app(scope, receive, send):
        seen["remote"] = remote.is_remote()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    sent = []

    async def send(msg):
        sent.append(msg)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    headers = [(b"authorization", auth.encode())] if auth else []
    scope = {"type": "http", "path": path, "headers": headers, "server": ("127.0.0.1", port)}
    g = remote.RemoteGate(app, gate, 7880)
    anyio.run(g, scope, receive, send)
    return sent[0]["status"], seen.get("remote")


def test_gate_local_port_passes_untouched(events):
    ra = make_access(enabled=False)
    assert _asgi_call(ra, 7878, "/gate") == (200, False)
    assert _asgi_call(ra, 7878, "/mcp", auth="Bearer wrong") == (200, False)


def test_gate_remote_port(events):
    ra = make_access()
    assert _asgi_call(ra, 7880) == (401, None)
    assert _asgi_call(ra, 7880, auth="Bearer wrong") == (401, None)
    assert _asgi_call(ra, 7880, "/gate", auth=f"Bearer {TOKEN}") == (404, None)
    assert _asgi_call(ra, 7880, auth=f"Bearer {TOKEN}") == (200, True)
    assert remote.is_remote() is False  # reset afterwards
    assert ra.active()
    ra.enabled = False
    assert _asgi_call(ra, 7880, auth=f"Bearer {TOKEN}") == (403, None)


def test_gate_passes_lifespan():
    import anyio

    calls = []

    async def app(scope, receive, send):
        calls.append(scope["type"])

    anyio.run(remote.RemoteGate(app, make_access(), 7880), {"type": "lifespan"}, None, None)
    assert calls == ["lifespan"]


# ================================================================ remote calls in the Hub
def test_remote_look_only_call_needs_no_ticket_and_no_lease(hub, events):
    hub.begin_remote("get_ui_tree")
    hub.end()
    assert hub.lease_session is None
    assert hub.holder == remote.REMOTE_SESSION


def test_local_call_still_needs_the_hooks_ticket(hub):
    with pytest.raises(GateError, match="NOT_APPROVED"):
        hub.begin("get_ui_tree")


def test_unattended_grants_the_lease_without_a_card(hub, events):
    hub.begin_remote("click_element", '{"element": "e12"}')
    hub.end()
    assert hub.pending == []
    assert hub.lease_session == remote.REMOTE_SESSION
    granted = [kw for e, kw in events if e == "takeover_granted"]
    assert granted and granted[0]["via"] == "unattended" and granted[0]["remote"] is True
    hub.begin_remote("type_text")  # the lease is reused, no second grant
    hub.end()
    assert len([e for e, _ in events if e == "takeover_granted"]) == 1
    assert hub.remote.active()


def test_attended_remote_asks_on_this_screen(hub, events):
    hub.remote.unattended = False
    answered = []

    def card():
        for _ in range(300):
            if hub.pending:
                req = hub.pending[0]
                answered.append((req.kind, req.project))
                hub.answer(req.id, "once")
                return
            time.sleep(0.01)

    t = threading.Thread(target=card)
    t.start()
    hub.begin_remote("press_keys", '{"keys": "ctrl+s"}')
    hub.end()
    t.join(3)
    assert answered == [("takeover", remote.REMOTE_PROJECT)]
    assert hub.lease_session == remote.REMOTE_SESSION


def test_attended_remote_not_now_is_declined(hub):
    hub.remote.unattended = False

    def card():
        for _ in range(300):
            if hub.pending:
                hub.answer(hub.pending[0].id, "deny")
                return
            time.sleep(0.01)

    t = threading.Thread(target=card)
    t.start()
    with pytest.raises(GateError, match="TAKEOVER_DECLINED"):
        hub.begin_remote("mouse_click")
    t.join(3)
    assert hub.lease_session is None


def test_unattended_only_while_remote_access_is_on(hub):
    hub.remote.enabled = False
    assert not hub.remote.unattended_now()
    with pytest.raises(GateError, match="REMOTE_OFF"):
        hub.begin_remote("click_element")
    with pytest.raises(GateError, match="REMOTE_OFF"):
        hub.begin_remote("janus_status")


def test_unattended_never_applies_to_local_sessions(hub, events):
    """A local session still gets the card even while remote unattended mode is on."""
    asked = []

    def card():
        for _ in range(300):
            if hub.pending:
                asked.append(hub.pending[0].kind)
                hub.answer(hub.pending[0].id, "deny")
                return
            time.sleep(0.01)

    t = threading.Thread(target=card)
    t.start()
    decision, reason = hub.gate("local-1", "auto", "click_element", "/home/u/p", "{}")
    t.join(3)
    assert asked == ["takeover"] and decision == "deny" and "TAKEOVER_DECLINED" in reason


def test_local_lease_makes_remote_input_busy(hub):
    hub.lease_session, hub.lease_project = "local-1", "p"
    hub.lease_since = hub.lease_last = time.time()
    with pytest.raises(GateError, match="BUSY"):
        hub.begin_remote("click_element")


def test_local_driver_makes_remote_busy(hub):
    hub.holder, hub.holder_last = "local-1", time.time()
    with pytest.raises(GateError, match="BUSY"):
        hub.begin_remote("get_ui_tree")
    hub.begin_remote("janus_status")  # status checks always work
    hub.end()


def test_f10_stops_remote_calls_and_drops_the_tunnel(hub, events):
    hub.begin_remote("click_element")
    hub.end()
    hub.kill("F10")
    assert hub.lease_session is None
    assert hub.remote.paused and hub.remote.tunnel.stopped >= 1
    with pytest.raises(GateError, match="STOPPED_BY_USER"):
        hub.begin_remote("get_ui_tree")
    hub.resume()
    assert not hub.remote.paused
    assert len(hub.remote.tunnel.started) == 1  # Resume brings the tunnel back


def test_take_back_refuses_remote_input_at_once(hub):
    hub.begin_remote("click_element")
    hub.end()
    hub.take_back()
    with pytest.raises(GateError, match="TAKEOVER_DECLINED"):
        hub.begin_remote("click_element")


@pytest.mark.parametrize("tool", ["trade_propose", "trade_close", "mt4_setup"])
def test_trading_is_local_only(hub, events, tool):
    with pytest.raises(GateError, match="LOCAL_ONLY") as e:
        hub.begin_remote(tool)
    assert "only available on the local PC" in str(e.value)
    assert ("remote_refused", {"reason": "trading is local only", "tool": tool}) in events
    hub.remote.unattended = False  # refused whatever the mode, without a card
    with pytest.raises(GateError, match="LOCAL_ONLY"):
        hub.begin_remote(tool)
    assert hub.pending == [] and hub.current is None


def test_every_trading_tool_is_local_only():
    import anyio

    from janus import server

    tools = {t.name for t in anyio.run(server.mcp.list_tools)}
    trading = {t for t in tools if t.startswith(("trade_", "mt4_"))}
    assert trading and trading <= state.REMOTE_LOCAL_ONLY_TOOLS <= tools


def _expire_cooldown(hub):
    hub.declined[remote.REMOTE_SESSION] = (time.time() - 1, "take_back")


@pytest.mark.parametrize("unattended", [True, False])
def test_take_back_stays_until_allowed_again_at_the_pc(hub, events, unattended):
    hub.begin_remote("click_element")
    hub.end()
    hub.remote.unattended = unattended
    hub.take_back()
    assert hub.remote.taken_back and "remote_taken_back" in [e for e, _ in events]
    _expire_cooldown(hub)  # the cooldown is over, but control doesn't come back by itself
    with pytest.raises(GateError, match="re-enabled at that PC"):
        hub.begin_remote("click_element")
    assert hub.pending == [] and hub.lease_session is None
    hub.begin_remote("get_ui_tree")  # looking still works
    hub.end()
    hub.remote.allow_again()  # menu: Allow remote control again
    assert not hub.remote.taken_back
    if not unattended:
        hub.remote.unattended = True  # (attended mode would show the card; not under test here)
    hub.begin_remote("click_element")
    hub.end()
    assert hub.lease_session == remote.REMOTE_SESSION


def test_switches_at_the_pc_also_re_enable(hub):
    hub.begin_remote("click_element")
    hub.end()
    hub.take_back()
    hub.remote.set_unattended(True)
    assert not hub.remote.taken_back
    hub.begin_remote("click_element")
    hub.end()
    hub.take_back()
    hub.remote.set_enabled(False)
    hub.remote.set_enabled(True)
    assert not hub.remote.taken_back
    assert "taken back" not in hub.remote.status_line()


def test_local_take_back_does_not_block_remote(hub):
    hub.lease_session, hub.lease_project = "local-1", "p"
    hub.lease_since = hub.lease_last = time.time()
    hub.take_back()
    assert not hub.remote.taken_back


def test_status_tells_the_agent_control_was_taken_back(hub, monkeypatch):
    from janus import server

    monkeypatch.setattr(server, "hub", hub)
    hub.begin_remote("click_element")
    hub.end()
    hub.take_back()
    assert "taken back" in hub.remote.status_line()
    mark = remote._remote.set(True)
    try:
        st = server._remote_status()
    finally:
        remote._remote.reset(mark)
    assert st["remote"]["keyboard_mouse_taken_back"] is True
    assert "Allow remote control again" in st["remote"]["taken_back_note"]
    assert "trade_close" in st["remote"]["local_only_tools"]


def test_switch_off_ends_remote_lease_and_saves(hub, tmp_config):
    hub.begin_remote("click_element")
    hub.end()
    hub.remote.set_enabled(False)
    assert hub.lease_session is None
    assert hub.remote.tunnel.stopped >= 1
    saved = json.loads((tmp_config / "config.json").read_text(encoding="utf-8"))
    assert saved["remote_access"] is False
    hub.remote.set_unattended(False)
    saved = json.loads((tmp_config / "config.json").read_text(encoding="utf-8"))
    assert saved == {"remote_access": False, "remote_unattended": False}


def test_settings_defaults():
    s = config.settings()
    assert s["remote_access"] is False  # off by default
    assert s["remote_unattended"] is True  # but on as soon as remote access is switched on
    assert s["remote_listen_port"] != 7878


# ================================================================ ssh command and backoff
def test_build_command():
    o = remote.TunnelOptions(host="203.0.113.10", user="tunnel", ssh_port=2222, remote_port=7879,
                             local_port=7880, key=r"C:\Users\me\.ssh\janus_tunnel",
                             ssh=r"C:\Windows\System32\OpenSSH\ssh.exe")
    cmd = remote.build_command(o)
    assert cmd[0].lower().endswith(r"openssh\ssh.exe")
    assert "-N" in cmd
    opts = {cmd[i + 1] for i, a in enumerate(cmd) if a == "-o"}
    assert {"BatchMode=yes", "ExitOnForwardFailure=yes", "ServerAliveInterval=30",
            "ServerAliveCountMax=3", "StrictHostKeyChecking=yes"} <= opts
    assert cmd[cmd.index("-R") + 1] == "localhost:7879:127.0.0.1:7880"
    assert cmd[cmd.index("-i") + 1] == o.key
    assert cmd[cmd.index("-p") + 1] == "2222"
    assert cmd[-1] == "tunnel@203.0.113.10"
    assert not any(a.startswith(("0.0.0.0", "*:")) for a in cmd)


def test_options_from_settings_and_problems(monkeypatch):
    monkeypatch.setenv("USERPROFILE", r"C:\Users\me")
    s = dict(config.DEFAULTS)
    o = remote.TunnelOptions.from_settings(s, 7880)
    assert o.key == r"C:\Users\me\.ssh\janus_tunnel"
    assert o.host == "159.65.130.184" and o.problem() == ""  # the relay droplet by default
    s["remote_host"] = remote.PLACEHOLDER_HOST
    assert "remote_host" in remote.TunnelOptions.from_settings(s, 7880).problem()
    s["remote_host"] = "droplet.example.com"
    assert remote.TunnelOptions.from_settings(s, 7880).problem() == ""
    s["remote_host"] = "evil -oProxyCommand=calc"
    assert remote.TunnelOptions.from_settings(s, 7880).problem()
    s["remote_host"] = "droplet.example.com"
    s["remote_user"] = "-oProxyCommand=calc"
    assert remote.TunnelOptions.from_settings(s, 7880).problem()


def test_backoff_delay():
    assert [remote.backoff_delay(n) for n in range(10)] == [1, 1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_explain():
    assert "Permission denied" in remote.explain("tunnel@1.2.3.4: Permission denied (publickey).")
    assert "host key" in remote.explain("Host key verification failed.")
    assert remote.explain("debug1: Authentications that can continue: publickey") == ""


# ================================================================ the supervisor (fake ssh)
class FakeProc:
    def __init__(self, lines, rc=255):
        self.stderr = [ln.encode() + b"\n" for ln in lines]
        self.rc, self.terminated = rc, False

    def wait(self):
        return self.rc

    def poll(self):
        return self.rc

    def terminate(self):
        self.terminated = True


def run_tunnel(script, waits_before_stop, clock=None):
    """Run a Tunnel whose ssh runs are `script` (lists of stderr lines). Returns (tunnel, delays,
    states seen, commands)."""
    procs = list(script)
    commands, delays, states = [], [], []
    done = threading.Event()

    def popen(cmd):
        commands.append(cmd)
        if not procs:
            raise OSError("no more fake runs")
        item = procs.pop(0)
        if isinstance(item, Exception):
            raise item
        return FakeProc(item)

    def wait(seconds):
        delays.append(seconds)
        if len(delays) >= waits_before_stop:
            done.set()
            return True
        return False

    t = remote.Tunnel(popen=popen, wait=wait, clock=clock)
    t.on_change = lambda: states.append((t.state, t.detail))
    opts = remote.TunnelOptions(host="203.0.113.10", key="k", ssh="ssh.exe")
    t.start(opts)
    assert done.wait(5)
    t._thread.join(5)
    return t, delays, states, commands


def test_supervisor_backs_off_then_connects():
    up = ["debug1: Authenticated to 203.0.113.10",
          "debug1: remote forward success for: listen localhost:7879, connect 127.0.0.1:7880",
          "Connection to 203.0.113.10 closed by remote host."]
    _, delays, states, commands = run_tunnel(
        [["ssh: connect to host 203.0.113.10 port 22: Connection timed out"],
         ["ssh: connect to host 203.0.113.10 port 22: Connection timed out"],
         up,
         ["tunnel@203.0.113.10: Permission denied (publickey)."]],
        waits_before_stop=4)
    assert delays[:2] == [1.0, 2.0]          # 1 s, then 2 s
    assert delays[2] == 4.0                  # dropped quickly after connecting: keep backing off
    assert delays[3] == 8.0
    seen = [s for s, _ in states]
    assert "connecting" in seen and "connected" in seen and "reconnecting" in seen
    assert states[-1][0] == "error" and "Permission denied" in states[-1][1]
    assert len(commands) == 4 and all(c == commands[0] for c in commands)


def test_supervisor_resets_backoff_after_a_stable_connection():
    ticks = iter([0.0, 1000.0, 1000.0, 2000.0, 2000.0, 3000.0])  # each run stays up 1000 s
    up = ["debug1: remote forward success for: listen localhost:7879, connect 127.0.0.1:7880"]
    _, delays, _, _ = run_tunnel([up, up, up], waits_before_stop=3,
                                 clock=lambda: next(ticks, 9999.0))
    assert delays == [1.0, 1.0, 1.0]


def test_supervisor_ignores_ssh_chatter():
    _, _, states, _ = run_tunnel(
        [["OpenSSH_for_Windows_9.5p1, LibreSSL 3.8.2",
          "debug1: Connecting to 203.0.113.10 [203.0.113.10] port 22.",
          "Host key verification failed.",
          "Transferred: sent 2000, received 3000 bytes, in 0.1 seconds"]],
        waits_before_stop=1)
    assert states[-1][0] == "error" and "host key" in states[-1][1]


def test_supervisor_reports_missing_ssh():
    _, _, states, _ = run_tunnel([FileNotFoundError(2, "not found")], waits_before_stop=1)
    assert states[-1][0] == "error" and "OpenSSH" in states[-1][1]


def test_supervisor_refuses_placeholder_host():
    t = remote.Tunnel(popen=lambda cmd: pytest.fail("must not start ssh"))
    t.start(remote.TunnelOptions(host=remote.PLACEHOLDER_HOST))
    t._thread.join(2)
    assert t.state == "error" and "remote_host" in t.detail


def test_supervisor_stop_kills_ssh():
    started = threading.Event()
    release = threading.Event()

    class Hanging:
        """An ssh that stays connected until terminated."""

        def __init__(self):
            self.terminated = False

        @property
        def stderr(self):
            return self._lines()

        def _lines(self):
            started.set()
            release.wait(5)
            yield from ()

        def wait(self):
            return 0

        def poll(self):
            return 0 if self.terminated else None

        def terminate(self):
            self.terminated = True
            release.set()

    procs = []

    def popen(cmd):
        p = Hanging()
        procs.append(p)
        return p

    t = remote.Tunnel(popen=popen)
    t.start(remote.TunnelOptions(host="203.0.113.10", key="k", ssh="ssh.exe"))
    assert started.wait(2)
    t.stop()
    assert procs[0].terminated and t.state == "off" and not t.running()


# ================================================================ end to end through the real server
def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _rpc(port, msg, token=None, session=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session:
        headers["Mcp-Session-Id"] = session
    req = urllib.request.Request(f"http://127.0.0.1:{port}/mcp", data=json.dumps(msg).encode(),
                                 headers=headers, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=20) as resp:
        sid = resp.headers.get("mcp-session-id")
        body = resp.read().decode()
    out = []
    for line in body.splitlines():
        if line.startswith("data:"):
            out.append(json.loads(line[5:]))
    if not out and body.strip():
        out.append(json.loads(body))
    return sid, out


def _status_via(port, token=None):
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "remote-test", "version": "0"}}}
    sid, _ = _rpc(port, init, token)
    _rpc(port, {"jsonrpc": "2.0", "method": "notifications/initialized"}, token, sid)
    _, out = _rpc(port, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                         "params": {"name": "janus_status", "arguments": {}}}, token, sid)
    result = next(m for m in out if m.get("id") == 2)["result"]
    return json.loads(result["content"][0]["text"])


def test_end_to_end_remote_marking_through_the_mcp_server(hub, monkeypatch):
    """The real MCP app on two local ports: the tunnel port needs the token and its calls are seen
    as remote by the tools; the local port is unchanged."""
    import anyio
    import uvicorn

    from janus import server

    monkeypatch.setattr(server, "hub", hub)
    local_port, remote_port = _free_port(), _free_port()
    hub.remote.listen_port = remote_port
    socks = [server._listen(local_port), server._listen(remote_port)]
    app = server.build_app(hub.remote, remote_port)
    srv = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    th = threading.Thread(target=lambda: anyio.run(srv.serve, socks), daemon=True)
    th.start()
    try:
        for _ in range(100):
            if srv.started:
                break
            time.sleep(0.05)
        assert srv.started
        assert _status_via(local_port)["connection"] == "local"
        st = _status_via(remote_port, TOKEN)
        assert st["connection"] == "remote" and st["remote"]["unattended"] is True
        with pytest.raises(urllib.error.HTTPError) as e:
            _status_via(remote_port, "wrong")
        assert e.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as e:
            _status_via(remote_port)
        assert e.value.code == 401
        hub.remote.enabled = False
        with pytest.raises(urllib.error.HTTPError) as e:
            _status_via(remote_port, TOKEN)
        assert e.value.code == 403
    finally:
        srv.should_exit = True
        th.join(10)


# ================================================================ "How to use Janus Remote" guide
def test_guide_path_from_source():
    p = config.remote_guide_path(frozen=False)
    assert p.is_file() and p.name == "janus-remote.html" and p.parent.name == "docs"
    html = p.read_text(encoding="utf-8")
    assert "Janus Remote is controlling this PC" in html  # same words as the banner
    assert "<script" not in html and "http://" not in html and "https://" not in html  # offline


def test_guide_path_when_frozen(tmp_path, monkeypatch):
    import sys

    assert config.remote_guide_path(frozen=True, bundle=str(tmp_path)) == \
        tmp_path / "docs" / "janus-remote.html"
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    assert config.remote_guide_path(frozen=True) == tmp_path / "bundle" / "docs" / "janus-remote.html"


def test_build_ships_the_guide():
    from pathlib import Path

    spec = (Path(__file__).resolve().parents[1] / "janus.spec").read_text(encoding="utf-8")
    assert '("docs/janus-remote.html", "docs")' in spec  # lands where remote_guide_path looks


def test_remote_menu_has_the_guide_item(hub, monkeypatch):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from janus.engine import chrome
    from janus.overlay import window

    app = QApplication.instance() or QApplication([])  # noqa: F841 - Qt needs it alive
    cube = type("Cube", (), {"hub": hub})()
    sub = window.CubeWindow._remote_menu(cube, None)
    items = [a for a in sub.actions() if not a.isSeparator()]
    guide = [a for a in items if a.text() == "How to use Janus Remote…"]
    assert len(guide) == 1 and guide[0].isEnabled()
    assert items.index(guide[0]) == 1  # right under the status line

    opened = []
    monkeypatch.setattr(chrome, "open_page", lambda target, **kw: opened.append(("chrome", target)))
    guide[0].trigger()
    assert opened == [("chrome", str(config.remote_guide_path()))]

    def no_profile(target, **kw):
        raise chrome.ProfileNotFound("no such profile")

    monkeypatch.setattr(chrome, "open_page", no_profile)
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(("default", p)), raising=False)
    assert window.open_remote_guide() == "default"
    assert opened[-1] == ("default", str(config.remote_guide_path()))
