"""Watch with me: a video's captions + changing screens -> one folder per video.
No Chrome, no Live Captions: fake windows and a fake Live Captions.

    uv run pytest tests/watch_test.py
"""
import json
from pathlib import Path

import anyio
import pytest
from PIL import Image, ImageDraw
from starlette.requests import Request

from janus import server
from janus.config import READER_EXTENSION_ID
from janus.watch import (
    FRAME_MOTION_GAP,
    IDLE_STOP,
    PAGE_GONE,
    PAGE_WAIT,
    Frames,
    WatchWithMe,
    align,
    video_name,
    window_title,
)

EXT = f"chrome-extension://{READER_EXTENSION_ID}"
YT = "Laravel queues in 10 minutes - YouTube"


# ---------------- lining up caption views
def merged(*views):
    from janus.watch import Segment

    seg = Segment("live")
    for v in views:
        seg.feed(v, 0, None)
    return " ".join(seg.words)


def test_a_scrolling_view_keeps_the_earlier_words():
    assert merged("today we will set up", "today we will set up the queue worker",
                  "set up the queue worker and then run it") == \
        "today we will set up the queue worker and then run it"


def test_corrected_last_words_replace_ours():
    assert merged("run the cue", "run the queue worker") == "run the queue worker"
    assert merged("one two three four five six", "four five sicks seven") == \
        "one two three four five sicks seven"


def test_a_corrected_first_word_still_lines_up():
    assert merged("we open the config file now", "wee open the config file now and edit") == \
        "wee open the config file now and edit"
    assert align(["a", "b", "c", "d", "e", "f"], ["x", "c", "d", "e", "f", "g"]) == 1


def test_a_new_caption_with_no_overlap_is_added():
    assert merged("First caption here.", "Second one, all new.") == \
        "First caption here. Second one, all new."


def test_a_view_with_a_long_history_lines_up_by_its_end():
    old = [f"w{i}" for i in range(900)]
    from janus.watch import Segment

    seg = Segment("live")
    seg.feed(" ".join(old), 0, None)
    seg.feed(" ".join(old + ["new1", "new2"]), 1, None)
    assert seg.words[-3:] == ["w899", "new1", "new2"] and len(seg.words) == 400 + 2


def test_titles():
    assert window_title(f"{YT} - Google Chrome - junnotarte") == YT
    assert window_title("Movies & TV") == "Movies & TV"
    assert video_name("(3) " + YT) == "Laravel queues in 10 minutes"


# ---------------- fakes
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


def screen(kind="slide", n=0):
    """A 640x360 picture: a slide with n lines of text, or a talking head moved by n pixels."""
    img = Image.new("RGB", (640, 360), "white")
    d = ImageDraw.Draw(img)
    if kind == "slide":
        for i in range(n):
            d.rectangle([40, 30 + i * 30, 600, 44 + i * 30], fill="black")
    else:
        d.ellipse([280 + n, 100, 360 + n, 200], fill="brown")
    return img


class FakeWin:
    def __init__(self, title="Media Player", app="Video.UI.exe"):
        self.windows = {101: {"title": title, "app": app, "minimized": False}}
        self.pictures = []
        self.last = 101

    def target(self):
        return self.last

    def info(self, hwnd):
        w = self.windows.get(hwnd)
        return dict(w, handle=hwnd, foreground=True) if w else None

    def title(self, hwnd):
        return self.windows.get(hwnd, {}).get("title", "")

    def capture(self, hwnd):
        return self.pictures.pop(0) if self.pictures else None

    def thread_init(self):
        pass


class FakeLive:
    def __init__(self, ours=True):
        self.on = False
        self.ours = ours
        self.views = []
        self.shown = False
        self.starts = 0
        self.setup = False

    def start(self):
        self.on, self.starts = True, self.starts + 1

    def text(self):
        if not self.on:
            return None
        return self.views.pop(0) if self.views else ""

    def show(self):
        self.shown = True

    def stop(self):
        self.on = False


@pytest.fixture
def make(tmp_path):
    def make(title="Media Player", app="Video.UI.exe", ours=True):
        return WatchWithMe(FakeHub(), folder=tmp_path / "watch", clock=Clock(),
                           win=FakeWin(title, app), live=FakeLive(ours), threads=False)
    return make


def told(w):
    return [t for t, _ in w.hub.notify.calls]


def lines(w):
    if w.s is not None:  # the file is written every few seconds; write it now
        w.s.dirty = True
        w._write(w.s, force=True)
    folder = Path(w.status()["folder"])
    text = (folder / "watch.md").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.startswith(("[", "---"))], text


def step(w, seconds=1, view=None, picture=None):
    if view is not None:
        w.live.views.append(view)
    if picture is not None:
        w.win.pictures.append(picture)
    w.clock.t += seconds
    w.tick()


# ---------------- any video: Live Captions + pictures
def test_media_player_video_uses_live_captions(make):
    w = make()
    r = w.start()
    assert r["ok"] and w.live.on and w.status()["source"] == "live"
    assert told(w) == ["Watching with you"]
    assert Path(r["folder"]).name == "2026-11-26-1000-media-player"
    step(w, view="So first we install the package.")
    step(w, view="So first we install the package. Then we open the")
    step(w, view="install the package. Then we open the config file.")
    out = w.stop()
    assert out["ok"] and out["words"] == 12 and not w.live.on
    got, text = lines(w)
    assert got == ["[10:00:01] So first we install the package.",
                   "[10:00:02] Then we open the config file."]
    assert text.startswith("# Watched: Media Player\n")
    assert "Windows Live Captions" in text and "Video.UI.exe" in text
    assert told(w)[-1] == "Watched: Media Player"
    assert "12 words" in w.hub.notify.calls[-1][1] and "Ask your AI assistant" in w.hub.notify.calls[-1][1]


def test_users_own_live_captions_text_from_before_is_not_saved(make):
    w = make(ours=False)
    w.start()
    step(w, view="Earlier chat about lunch.")
    step(w, view="Earlier chat about lunch. Now the video says hello.")
    got, _ = lines(w)
    assert got == ["[10:00:02] Now the video says hello."]


def test_pictures_when_the_screen_changes_and_settles(make):
    w = make()
    w.start()
    step(w, 2, picture=screen("slide", 3))   # first look: kept
    step(w, 2, picture=screen("slide", 3))   # same: not kept
    step(w, 2, picture=screen("slide", 6))   # changed, still moving: not yet
    step(w, 2, picture=screen("slide", 6))   # settled: kept
    step(w, 2, picture=screen("slide", 6))
    assert w.status()["pictures"] == 2
    got, _ = lines(w)
    assert got == ["[10:00:02] (picture 1: frames/0001-100002.jpg)",
                   "[10:00:08] (picture 2: frames/0002-100008.jpg)"]
    assert (Path(w.status()["folder"]) / "frames" / "0002-100008.jpg").exists()


def test_a_talking_head_gives_few_pictures(tmp_path):
    f = Frames(tmp_path)
    t, kept = 0.0, 0
    for i in range(60):  # two minutes of a head moving about, a look every 2 s
        t += 2
        kept += f.consider(screen("head", (i % 5) * 12), t) is not None
    assert kept <= 1 + 120 // FRAME_MOTION_GAP


def test_pictures_and_words_in_time_order(make):
    w = make()
    w.start()
    step(w, 1, view="Open settings.")
    step(w, 2, picture=screen("slide", 2))
    step(w, 2, view="Open settings. Click Advanced.")
    got, _ = lines(w)
    assert got == ["[10:00:01] Open settings.", "[10:00:03] (picture 1: frames/0001-100003.jpg)",
                   "[10:00:05] Click Advanced."]


def test_live_captions_needing_setup_is_shown_once(make):
    w = make()
    w.start()
    w.live.text = lambda: None  # no text box yet
    for _ in range(25):
        step(w)
    assert w.live.shown and told(w).count("Watch with me: Live Captions needs your OK once") == 1


def test_live_captions_first_use_screen_is_told_at_once(make):
    w = make()
    w.start()
    w.live.text = lambda: None
    w.live.setup = True  # "Welcome to live captions … Yes, continue"
    step(w)
    assert w.live.shown and told(w)[-1] == "Watch with me: Live Captions needs your OK once"
    assert "Yes, continue" in w.hub.notify.calls[-1][1]


def test_no_sound_heard_is_told_once(make):
    w = make()
    w.start()
    for _ in range(100):
        step(w)
    assert told(w).count("Watch with me: no sound heard") == 1


def test_stops_when_the_window_closes_or_nothing_happens(make):
    w = make()
    w.start()
    w.win.windows.clear()
    step(w)
    assert not w.status()["watching"] and "window was closed" in w.hub.notify.calls[-1][1]
    w2 = make()
    w2.start()
    step(w2, view="Hello.")
    step(w2, IDLE_STOP + 5)
    assert not w2.status()["watching"] and "Nothing new for 15 minutes" in w2.hub.notify.calls[-1][1]


def test_no_window_to_watch(make):
    w = make()
    w.win.last = 0
    assert not w.start()["ok"] and "Click the video first" in w.hub.notify.calls[-1][1]


# ---------------- YouTube in Chrome: the page's captions
def page(w, text="", t=0.0, title=YT, active=True, captions=True, name="Laravel queues in 10 minutes",
         **extra):
    return w.page({"tab_title": title, "active": active, "captions_available": captions,
                   "title": name, "url": "https://www.youtube.com/watch?v=abc123", "time": t,
                   "text": text, **extra})


def chrome(make):
    return make(f"{YT} - Google Chrome - junnotarte", "chrome.exe")


def test_youtube_captions_with_the_video_time(make):
    w = chrome(make)
    w.start()
    assert w.status()["source"] == "wait" and not w.live.on
    assert page(w, t=61.0) == {"ok": True, "watch": True, "captions": "on"}
    assert w.status()["source"] == "page"
    w.clock.t += 1
    page(w, "In this video we set up", 62.0)
    w.clock.t += 1
    page(w, "In this video we set up Laravel queues.", 63.0)
    for _ in range(int(PAGE_WAIT) + 2):
        w.clock.t += 1
        page(w, "In this video we set up Laravel queues.", 63.0)
        w.tick()
    assert not w.live.on and w.live.starts == 0  # never needed
    w.stop()
    got, text = lines(w)
    assert got == ["[10:00:01 | 01:02] In this video we set up Laravel queues."]
    assert text.startswith("# Watched: Laravel queues in 10 minutes\n")
    assert "- Link: https://www.youtube.com/watch?v=abc123" in text
    assert "the video's own captions (YouTube)" in text


def test_only_the_watched_tab_counts(make):
    w = chrome(make)
    assert page(w)["watch"] is False  # not watching at all
    w.start()
    assert page(w, title="Some other video - YouTube")["watch"] is False
    assert page(w, active=False)["watch"] is False
    assert page(w, title="")["watch"] is False


def test_rewind_skip_and_next_video_are_marked(make):
    w = chrome(make)
    w.start()
    page(w, "Part one.", 10)
    w.clock.t += 1
    page(w, "Back again.", 4)
    w.clock.t += 1
    page(w, "Far ahead.", 90)
    w.clock.t += 1
    w.win.windows[101]["title"] = "Next lesson - YouTube - Google Chrome"
    page(w, "Lesson two.", 1, title="Next lesson - YouTube", name="Next lesson")
    w.stop()
    got, _ = lines(w)
    assert got == ["[10:00:00 | 00:10] Part one.", "--- rewound to 00:04 ---",
                   "[10:00:01 | 00:04] Back again.", "--- skipped ahead to 01:30 ---",
                   "[10:00:02 | 01:30] Far ahead.", "--- next video: Next lesson ---",
                   "[10:00:03 | 00:01] Lesson two."]


def jpeg_url(img):
    import base64
    import io

    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def test_pictures_from_the_youtube_video_itself(make):
    w = chrome(make)
    w.start()
    w.win.pictures = [screen("slide", 1)] * 10  # the window: not used while the page sends its own
    page(w, "Here is the code.", 75, picture=jpeg_url(screen("slide", 4)), frames="ok")
    for _ in range(4):
        step(w)
    assert len(w.win.pictures) == 10 and w.status()["pictures"] == 1
    got, _ = lines(w)
    assert got == ["[10:00:00 | 01:15] Here is the code.",
                   "[10:00:00 | 01:15] (picture 1: frames/0001-100000.jpg)"]
    saved = Image.open(Path(w.status()["folder"]) / "frames" / "0001-100000.jpg")
    assert saved.size == (640, 360)
    page(w, picture="data:image/jpeg;base64,bm90IGEgcGljdHVyZQ==", frames="ok")  # not a JPEG
    page(w, picture="data:image/png;base64,AAAA", frames="ok")
    assert w.status()["pictures"] == 1


def test_window_pictures_when_the_page_cant_send_its_own(make):
    w = chrome(make)
    w.start()
    w.win.pictures = [screen("slide", 3)]
    page(w, "Words.", 5, frames="blocked")
    step(w)
    assert w.status()["pictures"] == 1 and not w.win.pictures


def test_ads_are_not_saved(make):
    w = chrome(make)
    w.start()
    page(w, "Buy this car today", 3, ad=True)
    assert w.status()["words"] == 0


def test_youtube_without_captions_uses_live_captions(make):
    w = chrome(make)
    w.start()
    assert page(w, captions=False)["captions"] == "none"
    for _ in range(int(PAGE_WAIT) + 1):
        step(w)
    assert w.live.on and w.status()["source"] == "live"


def test_other_chrome_page_falls_back_after_the_wait(make):
    w = make("Udemy - Course - Google Chrome", "chrome.exe")
    w.start()
    step(w, int(PAGE_WAIT) - 1)
    assert not w.live.on
    step(w, 2)
    assert w.live.on


def test_page_gone_then_back(make):
    w = chrome(make)
    w.start()
    page(w, "First words here.", 5)
    step(w, PAGE_GONE + 1, view="Heard by live captions.")
    assert w.live.on and w.status()["source"] == "live"
    step(w, 1, view="Heard by live captions.")
    w.clock.t += 1
    page(w, "Back on the page.", 30)
    assert not w.live.on and w.status()["source"] == "page"
    w.stop()
    got, _ = lines(w)
    assert "--- captions now from Windows Live Captions ---" in got
    assert "--- captions now from the video (YouTube) ---" in got


def test_menu_and_recent(make):
    w = make()
    assert w.menu_label() == "Watch with me"
    assert w.status_line().startswith("Not watching")
    w.start()
    step(w, view="Hello there.")
    assert w.menu_label() == 'Stop watching "Media Player" (0 min)'
    assert w.status_line().startswith('Watching "Media Player"')
    assert not w.start()["ok"]  # one at a time
    w.toggle()
    assert w.menu_label() == "Watch with me"
    assert w.status_line().startswith('Last: "Media Player"')
    assert w.recent()[0]["label"].endswith("· Media Player")


# ---------------- the endpoint the extension calls
def request(body, origin):
    headers = [(b"content-type", b"application/json")]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": "/watch/page", "headers": headers,
                    "query_string": b""}, receive)


class Hub:
    def __init__(self, watch):
        self.watch = watch


def call(req):
    resp = anyio.run(server.watch_page, req)
    return resp.status_code, json.loads(resp.body)


BODY = {"tab_title": YT, "active": True, "captions_available": True, "title": "Laravel queues",
        "time": 3, "text": "Hello from the video."}


def test_only_the_extension_may_send(make, monkeypatch):
    w = chrome(make)
    w.start()
    monkeypatch.setattr(server, "hub", Hub(w))
    for origin in (None, "https://www.youtube.com", "chrome-extension://someotherextension"):
        code, body = call(request(BODY, origin))
        assert code == 403 and not body["ok"]
    assert w.status()["words"] == 0


def test_endpoint_saves_and_checks_input(make, monkeypatch):
    w = chrome(make)
    w.start()
    monkeypatch.setattr(server, "hub", Hub(w))
    code, body = call(request(BODY, EXT))
    assert code == 200 and body == {"ok": True, "watch": True, "captions": "on"}
    assert w.status()["words"] == 4
    assert call(request(b"not json", EXT))[0] == 400
    assert call(request([1, 2], EXT))[0] == 400
    monkeypatch.setattr(server, "hub", None)
    assert call(request(BODY, EXT))[0] == 503
