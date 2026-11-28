"""Read aloud for the Janus Reader Chrome extension. No sound: a fake voice.

    uv run pytest tests/reader_test.py
"""
import json
import time

import anyio
import pytest
from starlette.requests import Request

from janus import reader as reader_mod
from janus import server
from janus.config import READER_EXTENSION_ID
from janus.reader import SVSF_ASYNC, SVSF_IS_NOT_XML, SVSF_PURGE, Reader, clean_chunks

VOICES = ["Microsoft David Desktop - English (United States)",
          "Microsoft Zira Desktop - English (United States)"]


class Token:
    def __init__(self, name):
        self.name = name

    def GetDescription(self):
        return self.name


class Tokens:
    def __init__(self):
        self.Count = len(VOICES)

    def Item(self, i):
        return Token(VOICES[i])


class FakeVoice:
    def __init__(self):
        self.Rate = 0
        self.Voice = Token(VOICES[0])
        self.calls = []
        self.done = True
        self.pauses = 0   # SAPI counts them: each Pause needs a Resume

    def Pause(self):
        self.pauses += 1
        self.calls.append(("<pause>", 0))

    def Resume(self):
        self.pauses -= 1
        self.calls.append(("<resume>", 0))

    def Speak(self, text, flags):
        self.calls.append((text, flags))
        self.done = text == ""

    def WaitUntilDone(self, ms):
        return self.done and self.pauses == 0

    def GetVoices(self):
        return Tokens()


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def rd(tmp_path, monkeypatch):
    monkeypatch.setattr(reader_mod, "SETTINGS_FILE", tmp_path / "reader.json")
    voice = FakeVoice()
    r = Reader(voice_factory=lambda: voice)
    r.fake = voice
    assert wait_for(lambda: r.status()["voices"] == VOICES)
    return r


def test_clean_chunks():
    assert clean_chunks(["  Hello\n  world ", "", "   ", "Two"]) == ["Hello world", "Two"]
    assert clean_chunks(None) == []
    assert len(clean_chunks(["x"] * 6000)) == reader_mod.MAX_CHUNKS


def test_default_speed_is_a_bit_faster(rd):
    assert rd.status()["rate"] == 2
    assert rd.fake.Rate == 2


def test_speaks_each_paragraph_and_finishes(rd):
    assert rd.speak(["First paragraph.", "  ", "Second <b> & third"], "My page") == 2
    assert wait_for(lambda: len(rd.fake.calls) == 2)
    first, second = rd.fake.calls
    assert first == ("First paragraph.", SVSF_ASYNC | SVSF_PURGE | SVSF_IS_NOT_XML)
    assert second == ("Second <b> & third", SVSF_ASYNC | SVSF_IS_NOT_XML)
    st = rd.status()
    assert st["speaking"] and st["title"] == "My page" and st["parts"] == 2
    assert rd.status_line().startswith('Reading "My page"')
    rd.fake.done = True  # the voice reached the end
    assert wait_for(lambda: not rd.status()["speaking"])
    assert rd.status_line() == "Not reading"


def test_stop(rd):
    rd.speak(["Long text"], "Page")
    assert wait_for(lambda: rd.status()["speaking"])
    rd.stop()
    assert wait_for(lambda: not rd.status()["speaking"])
    assert rd.fake.calls[-1] == ("", SVSF_ASYNC | SVSF_PURGE)


def test_pause_and_resume(rd):
    rd.speak(["Long text", "More"], "Page")
    assert wait_for(lambda: rd.status()["state"] == "reading")
    assert rd.toggle() == "paused"
    assert wait_for(lambda: rd.status()["state"] == "paused")
    st = rd.status()
    assert st["paused"] and st["speaking"] and rd.fake.pauses == 1
    assert rd.status_line().startswith('Paused "Page"')
    rd.pause()  # pausing twice doesn't stack pauses
    rd.fake.done = True  # even if the voice says it's done, a paused reading is not finished
    time.sleep(0.7)
    assert rd.fake.pauses == 1 and rd.status()["state"] == "paused"
    rd.set_rate(4)  # speed changes still work while paused
    assert wait_for(lambda: rd.fake.Rate == 4)
    assert rd.toggle() == "reading"
    assert wait_for(lambda: rd.fake.pauses == 0)
    assert rd.fake.calls.count(("<pause>", 0)) == 1 and rd.fake.calls[-1] == ("<resume>", 0)
    assert wait_for(lambda: rd.status()["state"] == "idle")  # done=True: it finishes now


def test_stop_while_paused(rd):
    rd.speak(["Long text"], "Page")
    assert wait_for(lambda: rd.status()["speaking"])
    rd.pause()
    assert wait_for(lambda: rd.status()["paused"])
    rd.stop()
    assert wait_for(lambda: rd.status()["state"] == "idle")
    assert rd.fake.pauses == 0 and not rd.status()["paused"]
    assert rd.fake.calls[-2:] == [("", SVSF_ASYNC | SVSF_PURGE), ("<resume>", 0)]


def test_new_reading_while_paused_is_heard(rd):
    rd.speak(["Old"], "Old page")
    assert wait_for(lambda: rd.status()["speaking"])
    rd.pause()
    assert wait_for(lambda: rd.status()["paused"])
    rd.speak(["New"], "New page")
    assert wait_for(lambda: rd.status()["title"] == "New page")
    assert rd.status()["state"] == "reading" and rd.fake.pauses == 0


def test_pause_when_idle_does_nothing(rd):
    assert rd.toggle() == "idle"
    rd.pause()
    rd.resume()
    time.sleep(0.4)
    assert rd.fake.pauses == 0 and rd.fake.calls == [] and rd.status()["state"] == "idle"


def test_nothing_to_read_queues_nothing(rd):
    assert rd.speak(["", "   "], "Empty") == 0
    time.sleep(0.4)
    assert rd.fake.calls == [] and not rd.status()["speaking"]


def test_speed_and_voice_are_saved(rd, tmp_path):
    rd.set_rate(5)
    rd.set_voice(VOICES[1])
    assert wait_for(lambda: rd.fake.Rate == 5 and rd.status()["voice"] == VOICES[1])
    saved = json.loads((tmp_path / "reader.json").read_text(encoding="utf-8"))
    assert saved == {"rate": 5, "voice": VOICES[1]}
    rd.set_rate(99)
    assert rd.status()["rate"] == 10


# ---------------- the HTTP endpoints the extension calls
def request(path, body, origin):
    headers = [(b"content-type", b"application/json")]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": path, "headers": headers,
                    "query_string": b""}, receive)


class FakeHub:
    def __init__(self, reader):
        self.reader = reader


def call(handler, req):
    resp = anyio.run(handler, req)
    return resp.status_code, json.loads(resp.body)


EXT = f"chrome-extension://{READER_EXTENSION_ID}"


def test_only_the_extension_may_call(rd, monkeypatch):
    monkeypatch.setattr(server, "hub", FakeHub(rd))
    for origin in (None, "https://evil.example", "chrome-extension://someotherextensionid",
                   "null", "http://127.0.0.1:7878"):
        code, body = call(server.reader_speak, request("/reader/speak", {"chunks": ["hi"]}, origin))
        assert code == 403 and not body["ok"]
    assert rd.fake.calls == []


def test_speak_stop_status_from_the_extension(rd, monkeypatch):
    monkeypatch.setattr(server, "hub", FakeHub(rd))
    code, body = call(server.reader_speak, request(
        "/reader/speak", {"chunks": ["Hello there.", "Next."], "title": "Page", "mode": "here"}, EXT))
    assert code == 200 and body["ok"] and body["queued"] == 2
    assert wait_for(lambda: len(rd.fake.calls) == 2)
    code, body = call(server.reader_status, request("/reader/status", {}, EXT))
    assert code == 200 and body["speaking"] and body["title"] == "Page"
    code, body = call(server.reader_stop, request("/reader/stop", {}, EXT))
    assert code == 200 and body["ok"]
    assert wait_for(lambda: not rd.status()["speaking"])


def test_pause_resume_toggle_from_the_extension(rd, monkeypatch):
    monkeypatch.setattr(server, "hub", FakeHub(rd))
    events = []
    monkeypatch.setattr(server.audit, "record", lambda ev, **kw: events.append((ev, kw)))
    for handler, path in ((server.reader_pause, "/reader/pause"),
                          (server.reader_resume, "/reader/resume"),
                          (server.reader_toggle, "/reader/toggle")):
        code, body = call(handler, request(path, {}, "https://evil.example"))
        assert code == 403 and not body["ok"]
    assert events == []
    call(server.reader_speak, request("/reader/speak", {"chunks": ["Hello."], "title": "P"}, EXT))
    assert wait_for(lambda: rd.status()["state"] == "reading")
    code, body = call(server.reader_pause, request("/reader/pause", {}, EXT))
    assert code == 200 and body == {"ok": True, "state": "paused"}
    assert wait_for(lambda: rd.status()["state"] == "paused")
    code, body = call(server.reader_status, request("/reader/status", {}, EXT))
    assert body["state"] == "paused" and body["paused"]
    code, body = call(server.reader_toggle, request("/reader/toggle", {}, EXT))
    assert body["state"] == "reading"
    assert wait_for(lambda: rd.status()["state"] == "reading")
    call(server.reader_toggle, request("/reader/toggle", {}, EXT))
    assert wait_for(lambda: rd.status()["state"] == "paused")
    code, body = call(server.reader_resume, request("/reader/resume", {}, EXT))
    assert body["state"] == "reading"
    assert wait_for(lambda: rd.status()["state"] == "reading")
    assert [e for e, _ in events if e != "reader_speak"] == [
        "reader_pause", "reader_toggle", "reader_toggle", "reader_resume"]
    assert events[1][1] == {"by": "chrome", "before": "reading", "after": "paused"}


def test_bad_requests(rd, monkeypatch):
    monkeypatch.setattr(server, "hub", FakeHub(rd))
    assert call(server.reader_speak, request("/reader/speak", b"not json", EXT))[0] == 400
    assert call(server.reader_speak, request("/reader/speak", {"chunks": "text"}, EXT))[0] == 400
    monkeypatch.setattr(server, "hub", None)
    assert call(server.reader_speak, request("/reader/speak", {"chunks": ["x"]}, EXT))[0] == 503
