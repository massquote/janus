"""Meet notes: save what is said in a Google Meet call, from Meet's own captions (CC).

For when the Google account has no Meet transcripts: Claude follows the call from the captions.

- You start it in Meet: right-click → Janus Reader → "Take meeting notes". The extension
  (chrome-reader/meet.js) turns Meet's captions on, reads the caption blocks Meet shows
  (speaker + text) about once a second and posts the changed ones to /meet/update.
  "Stop meeting notes", or leaving the call, stops it.
- Meet rewrites a block as words arrive, corrects words, and drops the start of a very long block,
  so a block's text is merged word by word (merge_text), never just appended.
- Each meeting gets one text file in %LOCALAPPDATA%\\Janus\\meetings\\, one line per caption block:
  "[11:02:13] Me: what was said". Claude reads it and writes the notes (the meeting-notes skill).
- Nothing is saved unless you chose "Take meeting notes"; the cube menu can turn saving off.
"""

from __future__ import annotations

import json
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

log = logging.getLogger("janus.meetings")

MEET_DIR = DATA_DIR / "meetings"
SETTINGS_FILE = DATA_DIR / "meetings.json"
SAME_MEETING_GAP = 3 * 3600  # back in the same meeting within 3 hours: same file
LIVE_SECONDS = 45            # the extension reports every 10 s while in a call
MAX_LINES = 20_000
MAX_TEXT = 20_000
CODE = re.compile(r"^[a-z]{3,4}-[a-z]{4}-[a-z]{3}$")  # abc-defg-hij
_PUNCT = str.maketrans("", "", string.punctuation + "…“”‘’")


def _norm(word: str) -> str:
    return word.lower().translate(_PUNCT)


def _same_start(o: list[str], n: list[str]) -> bool:
    """Most of the first (up to) five words agree: Meet grew or corrected the same text."""
    k = min(5, len(o), len(n))
    hits = sum(o[i] == n[i] for i in range(k))
    return hits >= max(1, -(-k * 3 // 5))  # 60%, rounded up


def merge_text(old: str, new: str) -> str:
    """Meet's latest text for one caption block, merged with what we already have.

    - Same start: Meet added words or corrected some, so its new text replaces ours.
    - Meet dropped the start of a long block: keep our start, up to where its text now begins.
    - Neither (rare): a short block was rewritten (take the new text), else add the new text on."""
    ow, nw = old.split(), new.split()
    if not ow or not nw:
        return " ".join(nw or ow)
    o, n = [_norm(w) for w in ow], [_norm(w) for w in nw]
    if _same_start(o, n):
        return " ".join(nw)
    best, best_ratio = None, 0.0
    if len(n) >= 3:
        for p in range(1, len(o) - 2):
            if o[p:p + 3] != n[:3]:
                continue
            span = min(len(o) - p, len(n))
            ratio = sum(o[p + i] == n[i] for i in range(span)) / span
            if ratio >= 0.7 and ratio > best_ratio:
                best, best_ratio = p, ratio
    if best is not None:
        return " ".join(ow[:best] + nw)
    if len(o) <= 3:
        return " ".join(nw)
    return " ".join(ow + nw)


def _clean(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _tz() -> str:
    return "PHT" if time.strftime("%z") == "+0800" else time.strftime("%z")


@dataclass
class Line:
    id: str
    speaker: str
    text: str
    at: float
    raw: str = ""  # Meet's text as last sent, to skip repeats


@dataclass
class Meeting:
    code: str
    title: str
    joined: float
    last: float
    lines: dict[str, Line] = field(default_factory=dict)  # in the order first seen
    file: Path | None = None
    in_call: bool = True
    captions_on: bool = False
    announced: bool = False      # "notes on" shown; reset when they stop, so a restart says it again
    told_captions_off: bool = False


def render(m: Meeting) -> str:
    day = time.strftime("%a %d %b %Y", time.localtime(m.joined))
    start = time.strftime("%H:%M", time.localtime(m.joined))
    end = time.strftime("%H:%M", time.localtime(m.last))
    head = [
        f"# Meet: {m.title}",
        "",
        f"- Meeting: {m.code} (https://meet.google.com/{m.code})",
        f"- Date: {day}, {start} to {end} {_tz()}",
        (f"- Lines: {len(m.lines)}. From Meet's captions (CC), saved by Janus. "
         "Captions can mishear words and names."),
        "",
    ]
    body = [f"[{time.strftime('%H:%M:%S', time.localtime(ln.at))}] {ln.speaker}: {ln.text}"
            for ln in m.lines.values()]
    return "\n".join(head + body) + "\n"


class Meetings:
    def __init__(self, hub=None, folder: Path = MEET_DIR, settings: Path = SETTINGS_FILE,
                 clock=time.time):
        self.hub = hub
        self.folder = folder
        self.settings_file = settings
        self.clock = clock
        self.enabled = True
        self.my_name = "Me"  # Meet labels your own captions "You"; change it with my_name in meetings.json
        self._lock = threading.Lock()
        self._meetings: dict[str, Meeting] = {}
        self._current: Meeting | None = None
        self._load()

    # ---------------- from the extension (server thread)
    def update(self, body: dict) -> dict:
        code = _clean(body.get("meeting"), 20).lower()
        if not CODE.match(code):
            return {"ok": False, "error": "not a Meet call page"}
        now = self.clock()
        notes: list[tuple[str, str]] = []
        with self._lock:
            if not self.enabled:
                return {"ok": True, "capture": False}
            in_call = bool(body.get("in_call"))
            m = self._meetings.get(code)
            if m is None or now - m.last > SAME_MEETING_GAP:
                if not in_call:  # the waiting room: nothing to keep yet
                    return {"ok": True, "capture": True, "lines": 0}
                m = Meeting(code=code, title=code, joined=now, last=now)
                self._meetings[code] = m
            title = _clean(body.get("title"), 150)
            if title and title.lower() not in (code, "meet", "google meet"):
                m.title = title
            stopped = bool(body.get("stopped"))
            m.last, m.captions_on = now, bool(body.get("captions_on"))
            m.in_call = in_call and not stopped
            if self._apply(m, body.get("blocks"), now):
                self._write(m)
            if m.in_call and not m.announced:
                m.announced, m.told_captions_off = True, False
                audit.record("meet_start", meeting=code, title=m.title)
                notes.append(("Meet notes on", (f'Saving what is said in "{m.title}" from Meet\'s '
                                                "captions. Let the others know you're taking notes.")))
            elif not m.in_call and m.announced:
                m.announced = False
                if m.lines:
                    self._write(m)  # the end time in the header
                audit.record("meet_stop", meeting=code, lines=len(m.lines),
                             why="stopped" if stopped else "left the call")
                notes.append(("Meet notes saved", (f'{len(m.lines)} lines from "{m.title}". '
                                                   "Ask your AI assistant for the meeting notes.")))
            if body.get("captions_failed") and m.in_call and not m.told_captions_off:
                m.told_captions_off = True
                notes.append(("Meet notes: captions are off", ("Meet's captions are off, so nothing "
                              "is being saved. Press c (or the CC button) in Meet.")))
            self._current = m
            result = {"ok": True, "capture": True, "lines": len(m.lines)}
        for title, text in notes:
            self._notify(title, text)
        if body.get("debug"):
            log.warning("meet: captions are on but their layout wasn't understood; outline: %s",
                        str(body["debug"])[:4000])
        return result

    def _apply(self, m: Meeting, blocks, now: float) -> bool:
        if not isinstance(blocks, list):
            return False
        changed = False
        for b in blocks[:200]:
            if not isinstance(b, dict):
                continue
            bid, text = _clean(b.get("id"), 40), _clean(b.get("text"), MAX_TEXT)
            speaker = _clean(b.get("speaker"), 80) or "Someone"
            if speaker.lower() == "you":
                speaker = self.my_name
            if not bid or not text:
                continue
            line = m.lines.get(bid)
            if line is None:
                if len(m.lines) < MAX_LINES:
                    m.lines[bid] = Line(bid, speaker, text, now, text)
                    changed = True
            elif text != line.raw:
                line.text, line.raw, line.speaker = merge_text(line.text, text), text, speaker
                changed = True
        return changed

    def _write(self, m: Meeting) -> None:
        try:
            if m.file is None:
                self.folder.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%Y-%m-%d-%H%M", time.localtime(m.joined))
                m.file = self.folder / f"{stamp}-{m.code}.md"
            tmp = m.file.with_suffix(".tmp")
            tmp.write_text(render(m), encoding="utf-8")
            os.replace(tmp, m.file)
        except OSError:
            log.exception("could not save the meeting transcript")

    def _notify(self, title: str, text: str) -> None:
        if self.hub is not None:
            try:
                self.hub.notify.emit(title, text)
                self.hub.changed.emit()
            except RuntimeError:  # Qt object gone while quitting
                pass

    # ---------------- the cube menu
    def status(self) -> dict:
        with self._lock:
            m = self._current
            live = bool(m and m.in_call and self.clock() - m.last < LIVE_SECONDS)
            return {"enabled": self.enabled, "live": live, "meeting": m.code if m else "",
                    "title": m.title if m else "", "captions_on": bool(m and m.captions_on),
                    "lines": len(m.lines) if m else 0,
                    "file": str(m.file) if m and m.file else ""}

    def status_line(self) -> str:
        s = self.status()
        if not s["enabled"]:
            return "Off: meeting notes are not saved"
        if not s["meeting"]:
            return "Not taking notes (in Meet: right-click → Take meeting notes)"
        if not s["live"]:
            return f'Last: "{s["title"][:50]}" ({s["lines"]} lines)'
        if not s["captions_on"]:
            return f'Taking notes in "{s["title"][:50]}": captions are off (press c in Meet)'
        return f'Taking notes in "{s["title"][:50]}" ({s["lines"]} lines)'

    def recent(self, n: int = 6) -> list[dict]:
        try:
            # Newest activity first. Files written within the same file-time tick (coarse on some
            # drives) tie on mtime; the name (which starts with the meeting's start time,
            # YYYY-MM-DD-HHMM) then puts the later meeting first, so the order is always the same.
            files = sorted(self.folder.glob("*.md"), key=lambda p: (p.stat().st_mtime, p.name),
                           reverse=True)
        except OSError:
            return []
        out = []
        for p in files[:n]:
            try:
                with p.open(encoding="utf-8") as f:
                    title = f.readline().removeprefix("# Meet:").strip()
            except OSError:
                title = p.stem
            when = time.strftime("%a %d %b %H:%M", time.localtime(p.stat().st_mtime))
            out.append({"file": str(p), "label": f"{when} · {title}"})
        return out

    def set_enabled(self, on: bool) -> None:
        with self._lock:
            self.enabled = bool(on)
        self._save()
        audit.record("meet_capture", enabled=bool(on))

    # ---------------- settings
    def _load(self) -> None:
        try:
            data = json.loads(self.settings_file.read_text(encoding="utf-8"))
            self.enabled = bool(data.get("enabled", True))
            self.my_name = _clean(data.get("my_name"), 80) or self.my_name
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def _save(self) -> None:
        try:
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            self.settings_file.write_text(json.dumps({"enabled": self.enabled,
                                                      "my_name": self.my_name}), encoding="utf-8")
        except OSError:
            log.exception("could not save the Meet notes settings")
