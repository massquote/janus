"""Watch with me: save what a video says and shows, so Claude can learn from it (tutorials).

You watch a video, right-click the cube → "Watch with me", and the focused video is the one
Claude learns from.

- Cube menu → "Watch with me" takes the window you used last before clicking the cube (the
  video you are watching). "Stop watching" ends it; so does closing that window, or 15 minutes with
  nothing new.
- What's said:
  - YouTube in Chrome: the video's own captions. The Janus Reader extension (chrome-reader/
    watch.js) reads them, turns them on if needed, and posts them to /watch/page with the video's
    time. Janus matches the page to the watched window by its title.
  - Anything else (other sites, Loom, Media Player, a course app), or a YouTube video without
    captions: Windows Live Captions, which hears whatever is playing on this PC. Janus starts it,
    keeps its window minimized, and reads its text (UI Automation); it closes it again afterwards.
  Both show a rolling window of the latest words, corrected as they go, so each new view is lined
  up with the end of what we have (align) instead of being appended.
- What's shown: a picture of that window (only that window) whenever its screen changes and then
  settles: a new slide, new code, a settings page. A screen that keeps moving (a talking head)
  gives one picture every 45 s at most. At most 300 pictures.
- Each session is one folder, %LOCALAPPDATA%\\Janus\\watch\\<YYYY-MM-DD-HHMM>-<title>\\:
  watch.md (what was said, one sentence per line, with the pictures in time order) and frames\\.
  Claude reads it with the watch-with-me skill: a notes page, and a skill when it's worth keeping.
"""

from __future__ import annotations

import logging
import os
import re
import string
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import audit
from .config import DATA_DIR

log = logging.getLogger("janus.watch")

WATCH_DIR = DATA_DIR / "watch"
TICK = 1.0                 # seconds between looks
FRAME_EVERY = 2.0          # seconds between pictures of the window (compared, mostly not kept)
FRAME_MIN_GAP = 4.0        # a changed, settled screen: at most one picture this often
FRAME_MOTION_GAP = 45.0    # a screen that keeps moving: at most one picture this often
FRAME_WIDTH = 1600
MAX_FRAMES = 300
PAGE_WAIT = 6.0            # Chrome: wait this long for the page's captions before Live Captions
PAGE_GONE = 12.0           # the page stopped reporting: back to Live Captions
LIVE_SETUP_WAIT = 20.0     # Live Captions has no text box yet after this: it needs its first setup
QUIET_WARN = 90.0          # Live Captions heard nothing this long: is the sound on?
IDLE_STOP = 15 * 60        # nothing new said or shown for this long: the video is over
MAX_SECONDS = 4 * 3600
MAX_WORDS = 200_000
WRITE_EVERY = 3.0
TAIL = 400                 # how far back a new caption view may line up with what we have

# Apps that are never "the video": terminals, Explorer, the Start menu, Live Captions, Janus.
SKIP_APPS = {
    "windowsterminal.exe", "openconsole.exe", "conhost.exe", "cmd.exe", "powershell.exe",
    "pwsh.exe", "explorer.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "livecaptions.exe", "janus.exe", "taskmgr.exe", "lockapp.exe",
    "applicationframehost.exe",
}
_PUNCT = str.maketrans("", "", string.punctuation + "…“”‘’")
_CHROME_SUFFIX = re.compile(r"\s+-\s+Google Chrome.*$")


def _norm(word: str) -> str:
    return word.lower().translate(_PUNCT)


def _clean(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _tz() -> str:
    return "PHT" if time.strftime("%z") == "+0800" else time.strftime("%z")


def clock_time(t: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t))


def video_time(seconds: float) -> str:
    s = max(0, int(seconds))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:50].rstrip("-") or "video"


def window_title(raw: str) -> str:
    """ "How to X - YouTube - Google Chrome - junnotarte" → "How to X - YouTube"."""
    return _CHROME_SUFFIX.sub("", raw or "").strip()


def video_name(title: str) -> str:
    """The video's name from a tab title: "(3) How to X - YouTube" → "How to X"."""
    t = re.sub(r"^\(\d+\)\s*", "", title or "")
    return re.sub(r"\s+-\s+YouTube$", "", t).strip()


# ---------------------------------------------------------------- lining up caption views
def align(old: list[str], new: list[str]) -> int:
    """Where a caption view `new` (the latest words, maybe corrected) starts inside `old` (what we
    have): the merged words are old[:p] + new. len(old) when it doesn't overlap (all new words).

    Live Captions and YouTube show only the last line or two and scroll, so the view always reaches
    the end of what we have. Its start must match (one of its first three words may have been
    corrected), most of the overlap must agree, and the longest agreeing overlap wins."""
    if not new:
        return len(old)
    o = [_norm(w) for w in old[-TAIL:]]
    n = [_norm(w) for w in new]
    base = len(old) - len(o)
    best, best_hits = len(old), 0
    for p in range(max(0, len(o) - len(n) - 2), len(o)):
        span = min(len(o) - p, len(n))
        head = min(3, span)
        if sum(o[p + x] == n[x] for x in range(head)) < head - (head == 3):
            continue
        hits = sum(o[p + x] == n[x] for x in range(span))
        if hits / span >= 0.6 and hits > best_hits:
            best, best_hits = base + p, hits
    return best


@dataclass
class Segment:
    """A run of words from one source. A new one starts on a rewind or skip, another video in the
    same tab, or a switch between YouTube's captions and Live Captions."""
    source: str                       # "page" (YouTube's captions) or "live" (Live Captions)
    note: str = ""                    # shown above it: "rewound to 03:10"
    words: list[str] = field(default_factory=list)
    at: list[float] = field(default_factory=list)            # when each word was first seen
    vt: list[float | None] = field(default_factory=list)     # the video's time then (YouTube)
    last_view: str = ""
    last_vt: float | None = None
    skip: int = 0                     # leading words not shown (said before watching started)

    def feed(self, view: str, now: float, vt: float | None, baseline: bool = False) -> int:
        """Merge a caption view in; returns how many words were added. baseline: this view is
        what was already there (Live Captions open before watching), kept only to line up with."""
        new = view.split()[-TAIL:]  # a view holding a long history: its end is what matters
        if not new or view == self.last_view:
            return 0
        self.last_view = view
        if baseline and not self.words:
            self.words, self.at, self.vt = new, [now] * len(new), [vt] * len(new)
            self.skip = len(new)
            return 0
        before = len(self.words)
        p = align(self.words, new)
        self.words = self.words[:p] + new
        self.at = self.at[:len(self.words)] + [now] * (len(self.words) - len(self.at))
        self.vt = self.vt[:len(self.words)] + [vt] * (len(self.words) - len(self.vt))
        return max(0, len(self.words) - before)


def sentences(seg: Segment) -> list[tuple[float, float | None, str]]:
    """(first seen, video time, text) per sentence; a long run without full stops is cut at 40."""
    out, start = [], seg.skip
    for i in range(seg.skip, len(seg.words)):
        w = seg.words[i]
        if w.endswith((".", "?", "!")) or i - start >= 39 or i == len(seg.words) - 1:
            out.append((seg.at[start], seg.vt[start], " ".join(seg.words[start:i + 1])))
            start = i + 1
    return out


# ---------------------------------------------------------------- pictures
def _changed(a, b) -> float:
    """Share of the screen (16 x 9 areas) that differs between two small grey pictures."""
    from PIL import Image, ImageChops

    cells = ImageChops.difference(a, b).resize((16, 9), Image.BOX)
    return sum(v > 12 for v in cells.tobytes()) / 144


class Frames:
    """Keeps a picture when the window's screen changed and settled (or keeps moving: rarely)."""

    STILL = 0.02    # under this much change since the last look: the screen has settled
    CHANGE = 0.04   # at least this much different from the last kept picture: worth keeping

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.prev = None
        self.kept = None
        self.last_keep = float("-inf")
        self.count = 0

    def consider(self, img, now: float) -> str | None:
        """Look at a new picture of the window; returns its file name (frames/…) if kept."""
        from PIL import Image

        small = img.convert("L").resize((160, 90), Image.BILINEAR)
        moved = _changed(small, self.prev) if self.prev is not None else 1.0
        differs = _changed(small, self.kept) if self.kept is not None else 1.0
        self.prev = small
        if self.count >= MAX_FRAMES or differs < self.CHANGE:
            return None
        gap = FRAME_MIN_GAP if moved < self.STILL else FRAME_MOTION_GAP
        if now - self.last_keep < gap:
            return None
        out = img.convert("RGB")
        if out.width > FRAME_WIDTH:
            out = out.resize((FRAME_WIDTH, round(out.height * FRAME_WIDTH / out.width)),
                             Image.LANCZOS)
        name = self._save(now, lambda path: out.save(path, "JPEG", quality=80))
        if name:
            self.kept, self.last_keep = small, now
        return name

    def keep_jpeg(self, data: bytes, now: float) -> str | None:
        """A picture the YouTube page took from the video itself (already chosen and JPEG)."""
        if self.count >= MAX_FRAMES or not data.startswith(b"\xff\xd8") or len(data) > 4_000_000:
            return None
        return self._save(now, lambda path: path.write_bytes(data))

    def _save(self, now: float, write) -> str | None:
        self.count += 1
        name = f"frames/{self.count:04d}-{time.strftime('%H%M%S', time.localtime(now))}.jpg"
        try:
            self.folder.joinpath("frames").mkdir(parents=True, exist_ok=True)
            write(self.folder / name)
        except OSError:
            log.exception("could not save a picture")
            self.count -= 1
            return None
        return name


# ---------------------------------------------------------------- the session
@dataclass
class Session:
    hwnd: int
    app: str
    title: str
    started: float
    folder: Path
    chrome: bool
    segments: list[Segment] = field(default_factory=list)
    pictures: list[tuple[float, float | None, str]] = field(default_factory=list)
    source: str = "wait"           # "wait" (for the page), "page" or "live"
    url: str = ""
    video: str = ""                # the YouTube video's name
    page_seen: float = 0.0
    page_captions: bool = False
    page_frames: bool = False      # the page sends pictures from the video: no window pictures
    page_vt: float | None = None
    last_new: float = 0.0          # last new words or picture
    last_words: float = 0.0
    last_write: float = 0.0
    dirty: bool = True
    ended: float = 0.0
    live_since: float = 0.0
    told: set = field(default_factory=set)
    next_frame: float = 0.0

    live_attach: bool = False      # Live Captions was already open: its old text isn't ours

    def words(self) -> int:
        return sum(len(s.words) - s.skip for s in self.segments)

    def segment(self, source: str, note: str = "") -> Segment:
        seg = self.segments[-1] if self.segments else None
        if seg is None or seg.source != source or note:
            if seg is not None and not seg.words and not note:
                seg.source = source  # nothing said yet: just relabel it
                return seg
            seg = Segment(source, note)
            self.segments.append(seg)
        return seg


def render(s: Session) -> str:
    end = s.ended or s.last_new or s.started
    day = time.strftime("%a %d %b %Y", time.localtime(s.started))
    start, stop = (time.strftime("%H:%M", time.localtime(t)) for t in (s.started, end))
    sources = {seg.source for seg in s.segments if len(seg.words) > seg.skip}
    said = " and ".join(
        {"page": "the video's own captions (YouTube)",
         "live": "Windows Live Captions (what played on this PC)"}[x] for x in sorted(sources)
    ) or "nothing yet"
    head = [
        f"# Watched: {s.video or s.title}",
        "",
        f"- Window: {s.title} ({s.app})",
        *([f"- Link: {s.url}"] if s.url else []),
        f"- Date: {day}, {start} to {stop} {_tz()} ({max(1, round((end - s.started) / 60))} min)",
        f"- Words: {s.words()}, from {said}. Captions can mishear words and names.",
        f"- Pictures: {len(s.pictures)} in frames\\, taken when the screen changed.",
        "- Saved by Janus (cube → Watch with me). Lines: [clock time | video time] what was said.",
        "",
    ]
    items: list[tuple[float, int, str]] = []
    for n, seg in enumerate(s.segments):
        if seg.note and len(seg.words) > seg.skip:
            items.append((seg.at[seg.skip], n * 2, f"--- {seg.note} ---"))
        for at, vt, text in sentences(seg):
            stamp = clock_time(at) + (f" | {video_time(vt)}" if vt is not None else "")
            items.append((at, n * 2 + 1, f"[{stamp}] {text}"))
    pics = []
    for i, (at, vt, name) in enumerate(s.pictures, 1):
        stamp = clock_time(at) + (f" | {video_time(vt)}" if vt is not None else "")
        pics.append((at, -1, f"[{stamp}] (picture {i}: {name})"))
    # Pictures go between the lines by time; the lines keep their own order.
    body, pi = [], 0
    for item in items:
        while pi < len(pics) and pics[pi][0] < item[0]:
            body.append(pics[pi][2])
            pi += 1
        body.append(item[2])
    body += [p[2] for p in pics[pi:]]
    return "\n".join(head + body) + "\n"


# ---------------------------------------------------------------- Windows parts
class Win:
    """The windows: which one you used last, what it is, and a picture of it."""

    def __init__(self) -> None:
        self.last = 0
        self._apps: dict[int, str] = {}
        self._thread: threading.Thread | None = None

    def track(self) -> None:
        """Remember the last window you used that could be a video (not Janus, a terminal,
        Explorer or the Start menu), so clicking the cube doesn't change which one is meant."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._track, name="janus-watch-focus",
                                            daemon=True)
            self._thread.start()

    def _track(self) -> None:
        import win32gui

        while True:
            try:
                hwnd = win32gui.GetForegroundWindow()
                if hwnd and hwnd != self.last and self.could_be_video(hwnd):
                    self.last = hwnd
            except Exception:  # noqa: BLE001, S110 - a window closing while we look
                pass
            time.sleep(0.4)

    def app(self, hwnd: int) -> str:
        import psutil
        import win32process

        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == os.getpid():
            return "janus.exe"
        if pid not in self._apps:
            if len(self._apps) > 500:
                self._apps.clear()
            try:
                self._apps[pid] = psutil.Process(pid).name()
            except psutil.Error:
                return "?"
        return self._apps[pid]

    def could_be_video(self, hwnd: int) -> bool:
        import win32gui

        if not (win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd)
                and win32gui.GetWindowText(hwnd)):
            return False
        if win32gui.GetClassName(hwnd) in ("Shell_TrayWnd", "Progman", "WorkerW"):
            return False
        return self.app(hwnd).lower() not in SKIP_APPS

    def target(self) -> int:
        """The window to watch: the last one you used, else the top one that could be a video."""
        import win32gui

        if self.last and win32gui.IsWindow(self.last) and not win32gui.IsIconic(self.last):
            return self.last
        found = []

        def visit(hwnd, _):
            if not found and self.could_be_video(hwnd) and not win32gui.IsIconic(hwnd):
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                if right - left >= 320 and bottom - top >= 200:
                    found.append(hwnd)
            return True

        win32gui.EnumWindows(visit, None)
        return found[0] if found else 0

    def info(self, hwnd: int) -> dict | None:
        import win32gui

        from .engine import windows

        if not win32gui.IsWindow(hwnd):
            return None
        return windows._info(hwnd)

    def title(self, hwnd: int) -> str:
        import win32gui

        try:
            return win32gui.GetWindowText(hwnd)
        except Exception:  # noqa: BLE001 - a closed window has no title
            return ""

    def capture(self, hwnd: int):
        """A picture of just that window (even when covered), or None (minimized, closed)."""
        from .engine import see

        info = self.info(hwnd)
        if not info or info["minimized"] or info["width"] < 50 or info["height"] < 50:
            return None
        img = see._print_window(hwnd, info["width"], info["height"])
        if img is None and info["foreground"]:  # in front, so the screen shows only this window
            img = see._grab(info["x"], info["y"], info["width"], info["height"])
        return img

    def thread_init(self) -> None:
        from .engine import see

        see._com()


class LiveCaptions:
    """Windows 11 Live Captions: hears whatever plays on this PC. Janus reads its text box
    (UI Automation, AutomationId "CaptionsTextBlock"), as the LiveCaptions-Translator app does."""

    EXE = r"C:\Windows\System32\LiveCaptions.exe"
    CLASS = "LiveCaptionsDesktopWindow"

    def __init__(self) -> None:
        self.hwnd = 0
        self.ours = False      # Janus started it, so Janus hides it and closes it
        self.hidden = False
        self.setup = False     # it shows its first-use screen ("Welcome to live captions")
        self._el = None

    def available(self) -> bool:
        return os.path.exists(self.EXE)

    def start(self) -> None:
        import win32gui

        self.hwnd = win32gui.FindWindow(self.CLASS, None)
        self._el = None
        if self.hwnd:
            return  # already open (yours): read it, leave it as it is
        from .engine import procenv

        procenv.popen([self.EXE])
        self.ours, self.hidden = True, False

    def _find(self) -> None:
        import win32gui

        if not self.hwnd or not win32gui.IsWindow(self.hwnd):
            self.hwnd = win32gui.FindWindow(self.CLASS, None)
            self._el = None
        if self.hwnd and self._el is None:
            self._el = self._by_id("CaptionsTextBlock")
            # First use on this PC: Windows asks you to agree first. Only you can say yes.
            self.setup = self._el is None and self._by_id("PrivacyInfoTitleTextBlock") is not None
        if self._el is not None and self.ours and not self.hidden:
            self._hide()  # only once it is captioning: its first-use screen must stay visible

    def _by_id(self, automation_id: str):
        from pywinauto.uia_defines import IUIA

        uia = IUIA()
        cond = uia.iuia.CreatePropertyCondition(uia.UIA_dll.UIA_AutomationIdPropertyId,
                                                automation_id)
        return uia.iuia.ElementFromHandle(self.hwnd).FindFirst(uia.tree_scope["descendants"], cond)

    def _hide(self) -> None:
        """Minimized and off the taskbar; it keeps listening."""
        import win32con
        import win32gui

        style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        win32gui.ShowWindow(self.hwnd, win32con.SW_MINIMIZE)
        win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE, style | win32con.WS_EX_TOOLWINDOW)
        self.hidden = True

    def show(self) -> None:
        """Back on screen (it needs you for its first setup)."""
        import win32con
        import win32gui

        if self.hwnd and win32gui.IsWindow(self.hwnd):
            style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
            win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE,
                                   style & ~win32con.WS_EX_TOOLWINDOW)
            win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)

    def text(self) -> str | None:
        """Its text now; None while it isn't ready (starting, or waiting for its first setup)."""
        try:
            self._find()
            return self._el.CurrentName if self._el is not None else None
        except Exception:  # noqa: BLE001 - the window went away or was rebuilt: look again
            self._el = None
            return None

    def stop(self) -> None:
        if not self.ours:
            return
        import psutil

        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower() == "livecaptions.exe":
                try:
                    p.terminate()
                except psutil.Error:
                    pass
        self.hwnd, self._el, self.ours, self.hidden = 0, None, False, False


# ---------------------------------------------------------------- the watcher
class WatchWithMe:
    def __init__(self, hub=None, folder: Path = WATCH_DIR, clock=time.time, win=None, live=None,
                 threads: bool = True) -> None:
        self.hub = hub
        self.folder = Path(folder)
        self.clock = clock
        self.win = win or Win()
        self.live = live or LiveCaptions()
        self.threads = threads
        self.s: Session | None = None
        self.last: Session | None = None
        self._lock = threading.RLock()
        self._frames: Frames | None = None
        self._live_on = False
        if threads:
            self.win.track()

    # ---------- start / stop (cube menu)
    def start(self, hwnd: int = 0) -> dict:
        with self._lock:
            if self.s is not None:
                return {"ok": False, "error": f'Already watching "{self.s.title}"'}
            hwnd = hwnd or self.win.target()
            info = self.win.info(hwnd) if hwnd else None
            if not info:
                self._notify("Watch with me", "I can't see a video window. Click the video first, "
                             "then right-click the cube → Watch with me.")
                return {"ok": False, "error": "no window"}
            now = self.clock()
            title = window_title(info["title"]) or info["app"]
            stamp = time.strftime("%Y-%m-%d-%H%M", time.localtime(now))
            folder = self.folder / f"{stamp}-{slug(video_name(title))}"
            n = 2
            while folder.exists():
                folder = self.folder / f"{stamp}-{slug(video_name(title))}-{n}"
                n += 1
            chrome = info["app"].lower() == "chrome.exe"
            self.s = s = Session(hwnd=hwnd, app=info["app"], title=title, started=now,
                                 folder=folder, chrome=chrome, last_new=now, last_words=now)
            s.video = video_name(title) if "YouTube" in title else ""
            self._frames = Frames(folder)
            if not chrome:
                self._use(s, "live", now)
        audit.record("watch_start", title=title, app=info["app"])
        self._notify("Watching with you", f'"{title[:80]}". I\'m saving what\'s said and the '
                     "screens that change. Right-click the cube → Stop watching when it's done.")
        if self.threads:
            threading.Thread(target=self._run, args=(s,), name="janus-watch", daemon=True).start()
        return {"ok": True, "title": title, "folder": str(folder)}

    def stop(self, why: str = "menu") -> dict:
        with self._lock:
            s = self.s
            if s is None:
                return {"ok": False, "error": "Not watching"}
            s.ended = self.clock()
            self.s, self.last = None, s
            s.dirty = True
            self._write(s, force=True)
        if self._live_on:
            self._live_on = False
            self._safe(self.live.stop)
        mins = max(1, round((s.ended - s.started) / 60))
        audit.record("watch_stop", title=s.title, why=why, minutes=mins, words=s.words(),
                     pictures=len(s.pictures), folder=str(s.folder))
        lead = {"closed": "The window was closed. ", "idle": "Nothing new for 15 minutes. ",
                "long": "That's 4 hours, the most in one go. "}.get(why, "")
        self._notify(f"Watched: {(s.video or s.title)[:60]}",
                     f"{lead}{mins} min, {s.words()} words, {len(s.pictures)} pictures saved. "
                     "Ask your AI assistant what it learned.")
        return {"ok": True, "folder": str(s.folder), "words": s.words(), "pictures": len(s.pictures)}

    def toggle(self) -> dict:
        return self.stop() if self.s is not None else self.start()

    # ---------- the YouTube page (watch.js through background.js)
    def page(self, body: dict) -> dict:
        now = self.clock()
        with self._lock:
            s = self.s
            if s is None or not s.chrome:
                return {"ok": True, "watch": False}
            tab = _clean(body.get("tab_title"), 300)
            if not (body.get("active") and len(tab) >= 3
                    and _clean(self.win.title(s.hwnd), 400).startswith(tab)):
                return {"ok": True, "watch": False}  # another tab or window: not the one watched
            s.page_seen = now
            s.page_captions = bool(body.get("captions_available"))
            url = _clean(body.get("url"), 300)
            if url.startswith("https://"):
                s.url = url
            name = _clean(body.get("title"), 200)
            try:
                vt = float(body.get("time"))
            except (TypeError, ValueError):
                vt = None
            if name and name != s.video:
                if s.video and s.words():
                    s.segment(s.source if s.source in ("page", "live") else "page",
                              f"next video: {name}")
                s.video, s.dirty = name, True
            s.page_vt = vt
            s.page_frames = body.get("frames") == "ok"
            picture = body.get("picture")
            if isinstance(picture, str) and picture.startswith("data:image/jpeg;base64,"):
                self._picture(s, picture, now, vt)
            if s.page_captions:
                self._use(s, "page", now)
                text = _clean(body.get("text"), 2000)
                if text and not body.get("ad"):
                    self._feed(s, "page", text, now, vt)
            return {"ok": True, "watch": True, "captions": "on" if s.page_captions else "none"}

    # ---------- the loop
    def _run(self, s: Session) -> None:
        self._safe(self.win.thread_init)
        while True:
            with self._lock:
                if self.s is not s:
                    return
            try:
                self.tick()
            except Exception:
                log.exception("watch: a look went wrong")
            time.sleep(TICK)

    def tick(self) -> None:
        now = self.clock()
        why = ""
        with self._lock:
            s = self.s
            if s is None:
                return
            if not self.win.info(s.hwnd):
                why = "closed"
            elif now - s.last_new > IDLE_STOP:
                why = "idle"
            elif now - s.started > MAX_SECONDS:
                why = "long"
            else:
                if s.chrome:
                    page_ok = s.page_captions and now - s.page_seen < PAGE_GONE
                    if page_ok:
                        self._use(s, "page", now)
                    elif now - s.started >= PAGE_WAIT:
                        self._use(s, "live", now)
                from_page = s.page_frames and now - s.page_seen < PAGE_GONE
                hwnd, look = s.hwnd, now >= s.next_frame and not from_page
                if look:
                    s.next_frame = now + FRAME_EVERY
        if why:
            self.stop(why)
            return
        if s.source == "live":
            self._listen(s, now)
        if look:
            img = self._safe(self.win.capture, hwnd)
            name = self._frames.consider(img, now) if img is not None and self._frames else None
            if name:
                with self._lock:
                    s.pictures.append((now, s.page_vt if s.source == "page" else None, name))
                    s.last_new, s.dirty = now, True
        with self._lock:
            if self.s is s:
                self._write(s)

    def _listen(self, s: Session, now: float) -> None:
        if not self._live_on:
            return
        text = self._safe(self.live.text)
        with self._lock:
            if text is None:
                first_use = bool(getattr(self.live, "setup", False))
                if ((first_use or now - s.live_since > LIVE_SETUP_WAIT)
                        and "setup" not in s.told):
                    s.told.add("setup")
                    self._safe(self.live.show)
                    self._notify("Watch with me: Live Captions needs your OK once",
                                 "Windows Live Captions is on screen (the bar at the top). It asks "
                                 "once whether it may caption sound on this PC: click Yes, continue "
                                 "(or Download) if you're happy. Watching carries on by itself.")
                return
            if text.strip():
                self._feed(s, "live", text, now, None, baseline=s.live_attach)
                s.live_attach = False
            elif (now - s.last_words > QUIET_WARN and now - s.live_since > QUIET_WARN
                  and "quiet" not in s.told):
                s.told.add("quiet")
                self._notify("Watch with me: no sound heard",
                             "Live Captions hasn't heard anything yet. Is the video's sound on? "
                             "It only hears sound playing on this PC. Pictures are still saved.")

    # ---------- helpers
    def _use(self, s: Session, source: str, now: float) -> None:
        if s.source == source:
            return
        note = ""
        if s.words():
            note = ("captions now from Windows Live Captions" if source == "live"
                    else "captions now from the video (YouTube)")
        s.segment(source, note)
        s.source = source
        if source == "live" and not self._live_on:
            s.live_since = now
            self._live_on = bool(self._safe(self._start_live))
            s.live_attach = self._live_on and not self.live.ours
        elif source == "page" and self._live_on:
            self._live_on = False
            self._safe(self.live.stop)

    def _start_live(self) -> bool:
        self.live.start()
        return True

    def _feed(self, s: Session, source: str, text: str, now: float, vt: float | None,
              baseline: bool = False) -> None:
        if s.words() >= MAX_WORDS:
            return
        seg = s.segment(source)
        if vt is not None and seg.last_vt is not None and seg.words:
            if vt < seg.last_vt - 3:
                seg = s.segment(source, f"rewound to {video_time(vt)}")
            elif vt > seg.last_vt + 20:
                seg = s.segment(source, f"skipped ahead to {video_time(vt)}")
        seg.last_vt = vt if vt is not None else seg.last_vt
        if seg.feed(text, now, vt, baseline):
            s.last_new = s.last_words = now
        s.dirty = True

    def _picture(self, s: Session, data_url: str, now: float, vt: float | None) -> None:
        import base64
        import binascii

        try:
            data = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        except (binascii.Error, ValueError):
            return
        name = self._frames.keep_jpeg(data, now) if self._frames else None
        if name:
            s.pictures.append((now, vt, name))
            s.last_new, s.dirty = now, True

    def _write(self, s: Session, force: bool = False) -> None:
        now = self.clock()
        if not s.dirty or (not force and now - s.last_write < WRITE_EVERY):
            return
        s.dirty, s.last_write = False, now
        try:
            s.folder.mkdir(parents=True, exist_ok=True)
            out = s.folder / "watch.md"
            tmp = out.with_suffix(".tmp")
            tmp.write_text(render(s), encoding="utf-8")
            os.replace(tmp, out)
        except OSError:
            log.exception("could not save what was watched")

    def _notify(self, title: str, text: str) -> None:
        if self.hub is not None:
            try:
                self.hub.notify.emit(title, text)
                self.hub.changed.emit()
            except RuntimeError:  # Qt object gone while quitting
                pass

    @staticmethod
    def _safe(fn, *args):
        try:
            return fn(*args)
        except Exception:
            log.exception("watch: %s failed", getattr(fn, "__name__", fn))
            return None

    # ---------- the cube menu
    def status(self) -> dict:
        with self._lock:
            s = self.s or self.last
            return {
                "watching": self.s is not None, "title": (s.video or s.title) if s else "",
                "minutes": round(((s.ended or self.clock()) - s.started) / 60) if s else 0,
                "words": s.words() if s else 0, "pictures": len(s.pictures) if s else 0,
                "source": s.source if s else "", "folder": str(s.folder) if s else "",
            }

    def menu_label(self) -> str:
        st = self.status()
        if not st["watching"]:
            return "Watch with me"
        return f'Stop watching "{st["title"][:40]}" ({st["minutes"]} min)'

    def status_line(self) -> str:
        st = self.status()
        if not st["title"]:
            return "Not watching (click the video, then cube → Watch with me)"
        src = {"page": "YouTube's captions", "live": "Live Captions",
               "wait": "looking for captions"}.get(st["source"], "")
        what = f'{st["minutes"]} min, {st["words"]} words, {st["pictures"]} pictures'
        if st["watching"]:
            return f'Watching "{st["title"][:45]}" ({what}; {src})'
        return f'Last: "{st["title"][:45]}" ({what})'

    def recent(self, n: int = 6) -> list[dict]:
        try:
            files = sorted(self.folder.glob("*/watch.md"), key=lambda p: p.stat().st_mtime,
                           reverse=True)
        except OSError:
            return []
        out = []
        for p in files[:n]:
            try:
                with p.open(encoding="utf-8") as f:
                    title = f.readline().removeprefix("# Watched:").strip()
            except OSError:
                title = p.parent.name
            when = time.strftime("%a %d %b %H:%M", time.localtime(p.stat().st_mtime))
            out.append({"file": str(p), "folder": str(p.parent), "label": f"{when} · {title}"})
        return out
