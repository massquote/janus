"""Meet notes: Meet's captions -> one transcript file per meeting. No Chrome.

    uv run pytest tests/meetings_test.py
"""
import json
from pathlib import Path

import anyio
import pytest
from starlette.requests import Request

from janus import server
from janus.config import READER_EXTENSION_ID
from janus.meetings import SAME_MEETING_GAP, Meetings, merge_text

EXT = f"chrome-extension://{READER_EXTENSION_ID}"


def words(a, b, swap=None):
    w = [f"w{i}" for i in range(a, b)]
    if swap:
        w[swap[0] - a] = swap[1]
    return " ".join(w)


# ---------------- merging Meet's rewrites of one caption block
def test_growing_and_corrected_text_replaces_ours():
    assert merge_text("Hello every", "Hello everyone, how are") == "Hello everyone, how are"
    assert merge_text("I want to by", "I want to buy a house") == "I want to buy a house"
    assert merge_text("hello everyone how are you", "Hello, everyone. How are you doing?") == \
        "Hello, everyone. How are you doing?"


def test_short_block_rewritten_from_the_first_word():
    assert merge_text("Hey there", "Hi there friend") == "Hi there friend"


def test_meet_dropped_the_start_of_a_long_block():
    merged = merge_text(words(0, 40), words(25, 45))
    assert merged == words(0, 45)
    assert merge_text(merged, words(30, 51)) == words(0, 51)  # dropped again later


def test_dropped_start_with_a_corrected_word_in_the_overlap():
    assert merge_text(words(0, 40), words(25, 45, swap=(31, "x"))) == \
        words(0, 25) + " " + words(25, 45, swap=(31, "x"))


def test_unrelated_text_is_added_not_lost():
    assert merge_text("a b c d e", "x y z") == "a b c d e x y z"
    assert merge_text("", "x y") == "x y"
    assert merge_text("x y", "") == "x y"


# ---------------- meetings and their files
class Clock:
    def __init__(self):
        self.t = 1_795_658_400.0  # Thu 26 Nov 2026 10:00 PHT

    def __call__(self):
        return self.t


class Signal:
    def __init__(self):
        self.calls = []

    def emit(self, *args):
        self.calls.append(args)


class FakeHub:
    def __init__(self):
        self.notify = Signal()
        self.changed = Signal()


@pytest.fixture
def mt(tmp_path):
    m = Meetings(FakeHub(), folder=tmp_path / "meetings", settings=tmp_path / "meetings.json",
                 clock=Clock())
    return m


def upd(mt, *blocks, in_call=True, captions=True, code="abc-defg-hij", title="Weekly sync", **extra):
    return mt.update({"meeting": code, "title": title, "in_call": in_call, "captions_on": captions,
                      "blocks": [{"id": i, "speaker": s, "text": t} for i, s, t in blocks], **extra})


def told(mt):
    return [title for title, _ in mt.hub.notify.calls]


def said(mt):
    text = Path(mt.status()["file"]).read_text(encoding="utf-8")
    return [ln.split("] ", 1)[1] for ln in text.splitlines() if ln.startswith("[")]


def test_waiting_room_saves_nothing(mt):
    assert upd(mt, in_call=False)["ok"]
    assert mt.status()["meeting"] == ""
    assert mt.status_line().startswith("Not taking notes")
    assert told(mt) == []
    assert not (mt.folder.exists() and list(mt.folder.iterdir()))


def test_in_call_without_captions_makes_no_file(mt):
    upd(mt, captions=False)
    assert mt.status()["live"] and mt.status()["file"] == ""
    assert "captions are off" in mt.status_line()


def test_captions_become_a_transcript(mt):
    r = upd(mt, ("p-1", "You", "Hello every"))
    assert r == {"ok": True, "capture": True, "lines": 1}
    mt.clock.t += 2
    upd(mt, ("p-1", "You", "Hello everyone, can you hear me?"), ("p-2", "Sam Lee", "Yes"))
    mt.clock.t += 2
    upd(mt, ("p-2", "Sam Lee", "Yes, loud and clear."))
    assert said(mt) == ["Me: Hello everyone, can you hear me?", "Sam Lee: Yes, loud and clear."]
    text = Path(mt.status()["file"]).read_text(encoding="utf-8")
    assert text.startswith("# Meet: Weekly sync\n")
    assert "- Meeting: abc-defg-hij (https://meet.google.com/abc-defg-hij)" in text
    assert "[10:00:00] Me:" in text and "[10:00:02] Sam Lee:" in text
    assert Path(mt.status()["file"]).name == "2026-11-26-1000-abc-defg-hij.md"
    assert mt.status_line() == 'Taking notes in "Weekly sync" (2 lines)'
    # told once that the meeting is being saved, with the reminder to tell the others
    notes = mt.hub.notify.calls
    assert len(notes) == 1 and notes[0][0] == "Meet notes on" and "Let the others know" in notes[0][1]


def test_long_block_keeps_what_meet_dropped(mt):
    upd(mt, ("p-1", "Thomas Roberts", words(0, 40)))
    upd(mt, ("p-1", "Thomas Roberts", words(25, 45)))
    assert said(mt) == ["Thomas Roberts: " + words(0, 45)]


def test_back_in_the_same_meeting_continues_the_file(mt):
    upd(mt, ("a-1", "You", "First part"))
    first = mt.status()["file"]
    upd(mt, in_call=False)
    mt.clock.t += 600
    upd(mt, ("b-1", "You", "Back again"))
    assert mt.status()["file"] == first
    assert said(mt) == ["Me: First part", "Me: Back again"]
    mt.clock.t += SAME_MEETING_GAP + 60
    upd(mt, ("c-1", "You", "Next day"))
    assert mt.status()["file"] != first
    assert said(mt) == ["Me: Next day"]
    assert [r["file"] for r in mt.recent()][1] == first


def test_turned_off_saves_nothing_and_stays_off(mt, tmp_path):
    mt.set_enabled(False)
    assert upd(mt, ("p-1", "You", "Secret")) == {"ok": True, "capture": False}
    assert mt.status_line().startswith("Off")
    assert not mt.folder.exists()
    again = Meetings(None, folder=mt.folder, settings=tmp_path / "meetings.json", clock=Clock())
    assert again.status()["enabled"] is False


def test_notes_on_then_stopped_then_on_again(mt):
    upd(mt, captions=False)
    assert told(mt) == ["Meet notes on"]  # right away, before anyone speaks
    upd(mt, ("p-1", "You", "Last words"), stopped=True)
    assert told(mt) == ["Meet notes on", "Meet notes saved"]
    assert "1 lines" in mt.hub.notify.calls[-1][1] and "Ask your AI assistant" in mt.hub.notify.calls[-1][1]
    assert said(mt) == ["Me: Last words"]  # the words sent with the stop are kept
    assert not mt.status()["live"] and mt.status_line() == 'Last: "Weekly sync" (1 lines)'
    mt.clock.t += 60
    upd(mt, ("p-2", "You", "Started again"))
    assert told(mt)[-1] == "Meet notes on" and mt.status()["live"]
    assert said(mt) == ["Me: Last words", "Me: Started again"]


def test_leaving_the_call_saves_and_says_so(mt):
    upd(mt, ("p-1", "You", "Bye all"))
    mt.clock.t += 5
    upd(mt, in_call=False, captions=False)
    assert told(mt) == ["Meet notes on", "Meet notes saved"]
    upd(mt, in_call=False, captions=False)
    assert len(told(mt)) == 2  # once


def test_captions_off_told_once(mt):
    upd(mt, captions=False, captions_failed=True)
    upd(mt, captions=False, captions_failed=True)
    assert told(mt) == ["Meet notes on", "Meet notes: captions are off"]
    assert "Press c" in mt.hub.notify.calls[-1][1]
    assert "captions are off" in mt.status_line()


def test_not_a_call_page(mt):
    assert not mt.update({"meeting": "landing", "in_call": True})["ok"]
    assert not mt.update({"meeting": "../../etc", "in_call": True})["ok"]


def test_title_falls_back_to_the_code(mt):
    upd(mt, ("p-1", "You", "Hi"), title="Meet")
    assert mt.status()["title"] == "abc-defg-hij"


# ---------------- the endpoint the extension calls
def request(body, origin):
    headers = [(b"content-type", b"application/json")]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": "/meet/update", "headers": headers,
                    "query_string": b""}, receive)


class Hub:
    def __init__(self, meetings):
        self.meetings = meetings


def call(req):
    resp = anyio.run(server.meet_update, req)
    return resp.status_code, json.loads(resp.body)


BODY = {"meeting": "abc-defg-hij", "title": "Weekly sync", "in_call": True, "captions_on": True,
        "blocks": [{"id": "p-1", "speaker": "You", "text": "Hello"}]}


def test_only_the_extension_may_send_captions(mt, monkeypatch):
    monkeypatch.setattr(server, "hub", Hub(mt))
    for origin in (None, "https://meet.google.com", "chrome-extension://someotherextension", "null"):
        code, body = call(request(BODY, origin))
        assert code == 403 and not body["ok"]
    assert mt.status()["meeting"] == ""


def test_endpoint_saves_and_checks_input(mt, monkeypatch):
    monkeypatch.setattr(server, "hub", Hub(mt))
    code, body = call(request(BODY, EXT))
    assert code == 200 and body == {"ok": True, "capture": True, "lines": 1}
    assert said(mt) == ["Me: Hello"]
    assert call(request(b"not json", EXT))[0] == 400
    assert call(request([1, 2], EXT))[0] == 400
    monkeypatch.setattr(server, "hub", None)
    assert call(request(BODY, EXT))[0] == 503
