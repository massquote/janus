"""Takeover lease: Janus asks before a session uses the keyboard and mouse. No desktop input, no
real card on screen: a fake card answers through Hub.answer like the buttons do.

    uv run pytest tests/takeover_test.py
    (from WSL: ./.venv/Scripts/python.exe -m pytest tests/takeover_test.py)
"""
import json
import threading
import time

import pytest

from janus import audit, config, state

LOOK_ONLY = {  # never ask for a takeover
    "janus_status", "list_windows", "screen_info", "screenshot", "get_ui_tree", "find_elements",
    "read_text", "wizard_view", "clipboard_get", "winget_search", "winget_list", "installed_apps",
    "wait_for_window", "wait_for_element", "need_user",
}
NO_DESKTOP_INPUT = {  # not look-only, but they send no keyboard/mouse input
    "clipboard_set", "winget_install", "winget_upgrade", "winget_uninstall",
    "trade_propose", "trade_close",
}
REQUIRED_INPUT = {
    "type_text", "press_keys", "mouse_click", "mouse_drag", "scroll", "click_element", "set_text",
    "element_action", "focus_window", "window_action", "launch_app", "open_path", "run_installer",
}


@pytest.fixture
def events(monkeypatch):
    got = []
    monkeypatch.setattr(audit, "record", lambda event, /, **kw: got.append((event, kw)))
    return got


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "SETTINGS_FILE", path)

    def write(**values):
        path.write_text(json.dumps(values), encoding="utf-8")

    return write


@pytest.fixture
def hub(cfg, events):
    h = state.Hub()
    h.foreground_title = lambda: "Fake window"
    h.attention = lambda: None
    return h


class FakeCard:
    """Watches hub.pending like the card does and clicks a button: "once" = Continue (or Allow
    once on a permission card), "deny" = Not now / Deny, None = don't answer."""

    def __init__(self, hub, answers=("once",)):
        self.hub, self.answers = hub, list(answers)
        self.seen = []  # every card shown: (kind, tool, project)
        self.reqs = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        done = set()
        while not self.stop.is_set():
            for req in list(self.hub.pending):
                if req.id in done:
                    continue
                done.add(req.id)
                self.seen.append((req.kind, req.tool, req.project))
                self.reqs.append(req)
                answer = self.answers.pop(0) if self.answers else None
                if answer:
                    time.sleep(0.05)
                    self.hub.answer(req.id, answer)
            time.sleep(0.01)

    def close(self):
        self.stop.set()
        self.thread.join(2)

    def takeovers(self):
        return [s for s in self.seen if s[0] == "takeover"]


def gate(hub, tool, session="s-aaaa1111", mode="auto", cwd="/home/u/projects/my-app", detail="{}"):
    return hub.gate(session, mode, tool, cwd, detail)


def names(events):
    return [e for e, _ in events]


# ---------------------------------------------------------------- classification
def test_required_input_tools_are_input():
    assert REQUIRED_INPUT <= state.INPUT_TOOLS
    assert not (LOOK_ONLY & state.INPUT_TOOLS)


def test_every_server_tool_is_classified():
    import anyio

    from janus import server

    tools = {t.name for t in anyio.run(server.mcp.list_tools)}
    assert tools, "no tools found"
    unclassified = tools - state.INPUT_TOOLS - LOOK_ONLY - NO_DESKTOP_INPUT
    assert not unclassified, f"decide input vs look-only for: {sorted(unclassified)}"
    assert state.INPUT_TOOLS <= tools  # no stale names


def test_no_tool_or_parameter_can_skip_the_takeover():
    import anyio

    from janus import server

    for t in anyio.run(server.mcp.list_tools):
        text = (t.name + json.dumps(t.input_schema)).lower()
        assert "takeover" not in text, t.name


# ---------------------------------------------------------------- look-only never prompts
def test_look_only_tools_never_prompt(hub, events):
    card = FakeCard(hub, answers=[])
    try:
        for tool in sorted(LOOK_ONLY | NO_DESKTOP_INPUT):
            assert gate(hub, tool)[0] == "defer", tool
    finally:
        card.close()
    assert card.seen == []
    assert "takeover_requested" not in names(events)


# ---------------------------------------------------------------- grant
def test_continue_grants_a_lease_and_later_input_does_not_ask(hub, events):
    card = FakeCard(hub, answers=["once"])
    try:
        detail = json.dumps({"text": "hi", "window": "Notepad", "skip_takeover": True})
        decision, _ = gate(hub, "type_text", detail=detail)
        assert decision == "defer"
        assert hub.lease_session == "s-aaaa1111" and hub.lease_project == "my-app"
        for tool in ("press_keys", "mouse_click", "click_element", "focus_window", "launch_app"):
            assert gate(hub, tool)[0] == "defer"
    finally:
        card.close()
    assert card.takeovers() == [("takeover", "type_text", "my-app")]
    req = card.reqs[0]
    assert req.labels == ("Continue", "Not now")
    assert req.detail == 'window "Notepad"' and req.where == "Fake window"
    assert names(events).count("takeover_requested") == 1
    assert names(events).count("takeover_granted") == 1


def test_input_tool_runs_only_with_ticket_and_lease(hub):
    card = FakeCard(hub, answers=["once"])
    try:
        gate(hub, "mouse_click")
    finally:
        card.close()
    hub.begin("mouse_click")  # ticket + lease: fine
    hub.end()
    assert gate(hub, "scroll")[0] == "defer"
    hub.take_back()
    with pytest.raises(state.GateError, match="TAKEOVER_DECLINED"):
        hub.begin("scroll")  # ticket from before, but the lease ended meanwhile


def test_parallel_calls_from_one_session_share_one_card(hub):
    card = FakeCard(hub, answers=[])  # answer by hand once both are waiting
    results = []
    threads = [threading.Thread(target=lambda t=t: results.append(gate(hub, t)[0]))
               for t in ("type_text", "press_keys")]
    try:
        for t in threads:
            t.start()
        deadline = time.time() + 5
        while time.time() < deadline and not card.reqs:
            time.sleep(0.01)
        time.sleep(0.2)
        assert len([r for r in hub.pending if r.kind == "takeover"]) == 1
        hub.answer(card.reqs[0].id, "once")
        for t in threads:
            t.join(5)
    finally:
        card.close()
    assert results == ["defer", "defer"]
    assert len(card.takeovers()) == 1


# ---------------------------------------------------------------- the lease ends
def test_idle_expiry_ends_the_lease_and_asks_again(hub, events):
    card = FakeCard(hub, answers=["once", "once"])
    try:
        gate(hub, "type_text")
        hub.lease_last = time.time() - 60
        hub.check_lease()
        assert hub.lease_session is not None  # default idle limit is 120 s
        hub.lease_last = time.time() - 121
        hub.check_lease()
        assert hub.lease_session is None
        ended = [kw for e, kw in events if e == "takeover_ended"]
        assert ended and ended[-1]["reason"] == "idle"
        assert gate(hub, "type_text")[0] == "defer"
    finally:
        card.close()
    assert len(card.takeovers()) == 2


def test_idle_seconds_come_from_config(cfg, events):
    cfg(takeover_idle_seconds=30)
    h = state.Hub()
    h.foreground_title, h.attention = (lambda: ""), (lambda: None)
    card = FakeCard(h, answers=["once"])
    try:
        gate(h, "press_keys")
    finally:
        card.close()
    h.lease_last = time.time() - 20
    h.check_lease()
    assert h.lease_session is not None
    h.lease_last = time.time() - 31
    h.check_lease()
    assert h.lease_session is None


def test_long_running_input_call_does_not_expire(hub):
    card = FakeCard(hub, answers=["once"])
    try:
        gate(hub, "run_installer")
    finally:
        card.close()
    hub.begin("run_installer")
    hub.lease_last = time.time() - 500
    hub.check_lease()
    assert hub.lease_session is not None
    hub.end()
    assert time.time() - hub.lease_last < 1  # idle counts from the end of the call


def test_f10_ends_the_lease(hub, events, monkeypatch):
    monkeypatch.setattr(state.inputs, "release_all", lambda: None)  # no real key-up events
    card = FakeCard(hub, answers=["once", "once"])
    try:
        gate(hub, "type_text")
        hub.kill("F10")
        assert hub.lease_session is None and hub.input_cancel.is_set()
        assert ("takeover_ended", "F10") in [(e, kw.get("reason")) for e, kw in events]
        assert gate(hub, "type_text")[1].startswith("STOPPED_BY_USER")
        hub.resume()
        assert gate(hub, "type_text")[0] == "defer"  # a fresh card after Resume
    finally:
        card.close()
    assert len(card.takeovers()) == 2


def test_take_back_ends_the_lease_with_a_cooldown(hub, events):
    card = FakeCard(hub, answers=["once"])
    try:
        gate(hub, "type_text")
        hub.take_back()
        assert hub.lease_session is None
        decision, reason = gate(hub, "type_text")
    finally:
        card.close()
    assert decision == "deny" and reason.startswith("TAKEOVER_DECLINED")
    assert "took back control" in reason
    assert len(card.takeovers()) == 1  # no new card straight after Take back control
    assert ("takeover_ended", "take_back") in [(e, kw.get("reason")) for e, kw in events]


# ---------------------------------------------------------------- declined
def test_not_now_refuses_and_cools_down_without_another_card(hub, events):
    card = FakeCard(hub, answers=["deny", "once"])
    try:
        decision, reason = gate(hub, "click_element")
        assert decision == "deny" and reason.startswith("TAKEOVER_DECLINED")
        assert "ask the user in chat" in reason and "Not now" in reason
        for _ in range(5):  # retrying in a loop gets refusals, not cards
            d, r = gate(hub, "click_element")
            assert d == "deny" and r.startswith("TAKEOVER_DECLINED")
        assert len(card.takeovers()) == 1
        assert gate(hub, "screenshot")[0] == "defer"  # looking is still fine
        until, why = hub.declined["s-aaaa1111"]
        assert 50 < until - time.time() <= 60 and why == "not now"
        hub.declined["s-aaaa1111"] = (time.time() - 1, why)  # cooldown over
        assert gate(hub, "click_element")[0] == "defer"
    finally:
        card.close()
    assert len(card.takeovers()) == 2
    declined = [kw for e, kw in events if e == "takeover_declined"]
    assert len(declined) == 1 and declined[0]["reason"] == "not now"


def test_no_answer_times_out_as_declined(hub, events, monkeypatch):
    monkeypatch.setattr(state, "TAKEOVER_ASK_TIMEOUT", 0.3)
    card = FakeCard(hub, answers=[None])
    try:
        decision, reason = gate(hub, "scroll")
    finally:
        card.close()
    assert decision == "deny" and reason.startswith("TAKEOVER_DECLINED")
    assert "did not answer" in reason
    assert hub.pending == []
    assert [kw["reason"] for e, kw in events if e == "takeover_declined"] == ["timeout"]


# ---------------------------------------------------------------- one session at a time
def test_other_session_gets_busy_while_one_holds_the_lease(hub):
    card = FakeCard(hub, answers=["once"])
    try:
        gate(hub, "type_text", session="A")
        d, r = gate(hub, "type_text", session="B")
        assert d == "deny" and r.startswith("BUSY")
        hub.holder_last = time.time() - 60  # A paused longer than the 20 s driver hold
        assert gate(hub, "screenshot", session="B")[0] == "defer"  # looking: as today
        d, r = gate(hub, "mouse_click", session="B")
        assert d == "deny" and r.startswith("BUSY")  # input: still A's lease
        assert hub.takeover("B", "x", "mouse_click", "{}")[1].startswith("BUSY")
    finally:
        card.close()
    assert len(card.takeovers()) == 1  # B never got a card


def test_other_session_is_busy_while_a_card_is_open(hub, monkeypatch):
    monkeypatch.setattr(state, "TAKEOVER_ASK_TIMEOUT", 1.0)
    card = FakeCard(hub, answers=[None])
    t = threading.Thread(target=lambda: gate(hub, "type_text", session="A"))
    try:
        t.start()
        time.sleep(0.2)
        d, r = gate(hub, "type_text", session="B")
        assert d == "deny" and r.startswith("BUSY")
        t.join(3)
    finally:
        card.close()


# ---------------------------------------------------------------- permission card, then takeover
def test_non_auto_session_sees_permission_then_takeover(hub):
    card = FakeCard(hub, answers=["once", "once"])
    try:
        decision, _ = gate(hub, "type_text", mode="default")
    finally:
        card.close()
    assert decision == "allow"
    assert [s[0] for s in card.seen] == ["gate", "takeover"]
    assert hub.lease_session == "s-aaaa1111"


def test_setting_off_means_no_card(cfg, events):
    cfg(ask_before_takeover=False)
    h = state.Hub()
    h.attention = lambda: None
    card = FakeCard(h, answers=[])
    try:
        assert gate(h, "type_text")[0] == "defer"
        h.begin("type_text")
        h.end()
    finally:
        card.close()
    assert card.seen == []
    assert ("takeover_setting", {"ask_before_takeover": False}) in events


def test_setting_is_read_once_at_start(cfg, hub):
    cfg(ask_before_takeover=False)  # written after Janus started: no effect until restart
    assert hub.ask_before_takeover is True


def test_config_values(cfg):
    assert config.ask_before_takeover() is True
    assert config.takeover_idle_seconds() == 120
    assert config.takeover_decline_cooldown() == 60
    cfg(takeover_idle_seconds=2, takeover_decline_cooldown_seconds=90.5)
    assert config.takeover_idle_seconds() == 10  # kept sensible
    assert config.takeover_decline_cooldown() == 90.5
    cfg(takeover_idle_seconds=True, ask_before_takeover="no")
    assert config.takeover_idle_seconds() == 120 and config.ask_before_takeover() is True


# ---------------------------------------------------------------- card text
def test_target_text():
    assert state.target_text("type_text", '{"text": "x", "window": "Notepad"}') == 'window "Notepad"'
    assert state.target_text("mouse_click", '{"x": 10, "y": 20}') == "at screen point (10, 20)"
    assert state.target_text("launch_app", '{"target": "chrome"}') == 'open "chrome"'
    cut = '{"text": "' + "a" * 390 + '", "window": "Chrome'  # the hook cuts at 400 characters
    assert state.target_text("type_text", '{"window": "Chrome", "text": "' + "a" * 390) \
        == 'window "Chrome"'
    assert state.target_text("type_text", cut) == 'window "Chrome"'
    assert state.target_text("scroll", "not json") == ""


def test_card_text_and_buttons_offscreen(hub, monkeypatch):
    """The real card widget on Qt's offscreen platform (nothing appears on the desktop)."""
    from PySide6.QtWidgets import QApplication, QWidget

    if QApplication.instance() is None:
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
        QApplication([])
    elif QApplication.platformName() != "offscreen":
        pytest.skip("needs Qt's offscreen platform")
    from janus.overlay import card as card_mod

    monkeypatch.setattr("janus.overlay.window.exclude_from_capture", lambda w: None)
    cube = QWidget()
    c = card_mod.PermissionCard(hub, cube)
    req = state.AskRequest(1, "s-aaaa1111bbbb", "takeover", "type_text", "my-app",
                           'window "Notepad"', kind="takeover", labels=("Continue", "Not now"),
                           timeout=110)
    req.where = "Untitled - Notepad"
    hub.pending.append(req)
    c.refresh()
    assert c.title.text() == "An AI agent wants to use your keyboard and mouse"
    assert "my-app" in c.who.text() and "s-aaaa11" in c.who.text()
    assert "type_text" in c.who.text() and "Take back control" in c.who.text()
    assert 'Target: window "Notepad"' in c.detail.text()
    assert "Window in front: Untitled - Notepad" in c.detail.text()
    assert c.once_btn.text() == "Continue" and c.deny_btn.text() == "Not now"
    assert c.session_btn.isHidden()
    assert "Counts as Not now in" in c.countdown.text()
    c.once_btn.click()
    assert req.decision == "once" and req.event.is_set()
    hub.pending.clear()
    c.refresh()
    c.deleteLater()
