"""Read text aloud with the Windows voice (SAPI), for the "Janus Reader" Chrome extension.

Right-click in Chrome → read the page from where you clicked (or all of it, or
the selected text), a bit faster than normal. The extension (chrome-reader/) works out the text
and posts it to Janus's /reader/speak; this module speaks it.

- One worker thread owns the SAPI voice (COM objects stay on the thread that made them).
- The text arrives as paragraphs ("chunks"); each is queued as its own utterance, so headings
  and paragraphs get a natural pause between them.
- Speed and voice are kept in %LOCALAPPDATA%\\Janus\\reader.json and set from the cube menu.
- Pause / resume: SAPI's own SpVoice.Pause()/Resume() on the voice's thread, so it carries on
  mid-sentence (it stops within a word or so: what the sound card already has still plays).
- Stop: the Chrome menu, the cube menu, or F10 (also while paused).
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time

from .config import DATA_DIR

log = logging.getLogger("janus.reader")

SETTINGS_FILE = DATA_DIR / "reader.json"
# SAPI rate runs from -10 to 10; each step is roughly 10% faster.
SPEEDS = [("Normal", 0), ("A bit faster (about 1.25×)", 2), ("Faster (about 1.4×)", 3),
          ("Fast (about 1.7×)", 5)]
DEFAULT_RATE = 2
MAX_CHUNKS = 5000
MAX_CHARS = 400_000

SVSF_ASYNC = 1
SVSF_PURGE = 2           # stop whatever is being read before this one
SVSF_IS_NOT_XML = 16     # read "<" and "&" as text, never as speech markup


def clean_chunks(chunks) -> list[str]:
    """Trimmed, non-empty paragraphs, within the size limits."""
    out: list[str] = []
    total = 0
    for c in chunks or []:
        t = " ".join(str(c).split())
        if not t:
            continue
        if total + len(t) > MAX_CHARS or len(out) >= MAX_CHUNKS:
            break
        out.append(t)
        total += len(t)
    return out


class Reader:
    def __init__(self, hub=None, voice_factory=None):
        self.hub = hub
        self._voice_factory = voice_factory  # tests pass a fake voice; None = the real SAPI voice
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self.rate = DEFAULT_RATE
        self.voice_name = ""     # "" = Windows' default voice
        self.voices: list[str] = []
        self.current_voice = ""  # description of the voice in use
        self.title = ""
        self.total = 0
        self.speaking = False    # a reading is under way (reading or paused)
        self.paused = False
        self.started_at = 0.0
        self._load()
        self._thread = threading.Thread(target=self._run, name="janus-reader", daemon=True)
        self._thread.start()

    # ---------------- called from the server, the menu and F10 (any thread)
    def speak(self, chunks, title: str = "") -> int:
        """Stop anything being read and read these paragraphs. Returns how many were queued."""
        parts = clean_chunks(chunks)
        if parts:
            self._q.put(("speak", parts, str(title)[:200]))
        return len(parts)

    def stop(self) -> None:
        self._q.put(("stop",))

    def pause(self) -> None:
        self._q.put(("pause",))

    def resume(self) -> None:
        self._q.put(("resume",))

    def toggle(self) -> str:
        """Pause if reading, resume if paused. Returns the state it will be in."""
        st = self.state()
        if st == "reading":
            self.pause()
            return "paused"
        if st == "paused":
            self.resume()
            return "reading"
        return "idle"

    def state(self) -> str:
        with self._lock:
            return "paused" if self.speaking and self.paused else (
                "reading" if self.speaking else "idle")

    def set_rate(self, rate: int) -> None:
        self.rate = max(-10, min(10, int(rate)))
        self._save()
        self._q.put(("rate", self.rate))

    def set_voice(self, name: str) -> None:
        self.voice_name = name
        self._save()
        self._q.put(("voice", name))

    def status(self) -> dict:
        with self._lock:
            state = "paused" if self.speaking and self.paused else (
                "reading" if self.speaking else "idle")
            return {"state": state, "speaking": self.speaking, "paused": state == "paused",
                    "title": self.title, "parts": self.total,
                    "rate": self.rate, "voice": self.current_voice or self.voice_name,
                    "voices": list(self.voices)}

    def status_line(self) -> str:
        s = self.status()
        if not s["speaking"]:
            return "Not reading"
        name = s["title"] or "a page"
        if s["paused"]:
            return f'Paused "{name[:60]}" ({s["parts"]} parts)'
        return f'Reading "{name[:60]}" ({s["parts"]} parts)'

    # ---------------- settings
    def _load(self) -> None:
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            self.rate = max(-10, min(10, int(data.get("rate", DEFAULT_RATE))))
            self.voice_name = str(data.get("voice", ""))
        except (OSError, ValueError, TypeError):
            pass

    def _save(self) -> None:
        try:
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS_FILE.write_text(json.dumps({"rate": self.rate, "voice": self.voice_name}),
                                     encoding="utf-8")
        except OSError:
            log.exception("could not save reader settings")

    # ---------------- the voice's own thread
    def _make_voice(self):
        if self._voice_factory is not None:
            return self._voice_factory()
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        return win32com.client.Dispatch("SAPI.SpVoice")

    def _apply_voice(self, voice, name: str) -> None:
        try:
            tokens = voice.GetVoices()
            names = [tokens.Item(i).GetDescription() for i in range(tokens.Count)]
            with self._lock:
                self.voices = names
            for i, n in enumerate(names):
                if name and n == name:
                    voice.Voice = tokens.Item(i)
                    break
            with self._lock:
                self.current_voice = voice.Voice.GetDescription()
        except Exception:
            log.exception("could not set the voice")

    def _changed(self) -> None:
        if self.hub is not None:
            try:
                self.hub.changed.emit()
            except RuntimeError:  # Qt object gone while quitting; the menu just shows older status
                log.debug("hub gone, status not refreshed")

    def _run(self) -> None:
        try:
            voice = self._make_voice()
            voice.Rate = self.rate
            self._apply_voice(voice, self.voice_name)
        except Exception:
            log.exception("the Windows voice is not available; reading is off")
            return
        pump = None
        if self._voice_factory is None:
            import pythoncom

            pump = pythoncom.PumpWaitingMessages
        while True:
            try:
                cmd = self._q.get(timeout=0.25)
            except queue.Empty:
                cmd = None
            try:
                if cmd is not None:
                    self._handle(voice, cmd)
                if pump:
                    pump()
                if (self.speaking and not self.paused and self._q.empty() and time.time() - self.started_at > 0.5
                        and voice.WaitUntilDone(0)):  # True once every queued part is read
                    with self._lock:
                        self.speaking = False
                    log.info("finished reading %r", self.title)
                    self._changed()
            except Exception:
                log.exception("reader error")

    def _unpause(self, voice) -> None:
        """SAPI counts pauses (each Pause needs a Resume); Janus pauses at most once."""
        if self.paused:
            voice.Resume()
            with self._lock:
                self.paused = False

    def _handle(self, voice, cmd) -> None:
        kind = cmd[0]
        if kind == "speak":
            parts, title = cmd[1], cmd[2]
            voice.Rate = self.rate
            voice.Speak(parts[0], SVSF_ASYNC | SVSF_PURGE | SVSF_IS_NOT_XML)
            for p in parts[1:]:
                voice.Speak(p, SVSF_ASYNC | SVSF_IS_NOT_XML)
            self._unpause(voice)  # a paused voice stays silent until resumed, even for new text
            with self._lock:
                self.title, self.total, self.speaking = title, len(parts), True
                self.started_at = time.time()
            log.info("reading %r: %d parts, %d characters, rate %d", title, len(parts),
                     sum(map(len, parts)), self.rate)
            self._changed()
        elif kind == "stop":
            voice.Speak("", SVSF_ASYNC | SVSF_PURGE)
            self._unpause(voice)  # nothing left to play; the next reading starts unpaused
            with self._lock:
                was = self.speaking
                self.speaking = False
            if was:
                log.info("stopped reading %r", self.title)
            self._changed()
        elif kind == "pause":
            if self.speaking and not self.paused:
                voice.Pause()
                with self._lock:
                    self.paused = True
                log.info("paused reading %r", self.title)
                self._changed()
        elif kind == "resume":
            if self.paused:
                self._unpause(voice)
                log.info("resumed reading %r", self.title)
                self._changed()
        elif kind == "rate":
            voice.Rate = cmd[1]
        elif kind == "voice":
            self._apply_voice(voice, cmd[1])
