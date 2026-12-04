"""The floating cube: frameless, transparent, always on top, draggable."""

import logging
import math
import os
import random
import time

from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from ..agents import (
    focus_session,
    launchable,
    list_sessions,
    open_agent,
    open_project,
    projects,
    warm_up,
)
from ..config import LOG_DIR
from .renderer import CubeRenderer
from .tumble import Tumble

log = logging.getLogger("janus.overlay")

SIZE = 150  # logical pixels

# colour, spin speed, energy, lightning, swirl speed, frame interval (ms), colours inside (0 = one colour)
# "active": about 1 turn per 1.9 s with more lightning, and vivid random colours inside; the glow
# and edges stay blue so the state still reads.
STATES = {
    "idle":   dict(c=(.25, .62, 1.0), spin=.25, int=.55, bolt=0.0, flow=.5, ms=40),
    "ask":    dict(c=(1.0, .62, .18), spin=.45, int=.75, bolt=0.0, flow=.8, ms=33),
    "active": dict(c=(.30, .69, 1.0), spin=3.0, int=1.15, bolt=1.4, flow=2.6, ms=16, mix=1.0),
    "stop":   dict(c=(1.0, .20, .25), spin=0.0, int=.30, bolt=0.0, flow=.1, ms=100),
    # halted: Claude is stuck and needs you (need_user); still, violet, pulsing
    "help":   dict(c=(.78, .36, 1.0), spin=0.0, int=.85, bolt=0.0, flow=.4, ms=33),
}


def _dot(state: str) -> QIcon:
    """A small round icon in the cube's colours: orange = waiting for you, blue = working."""
    r, g, b = STATES["ask" if state == "waiting" else "active"]["c"]
    pm = QPixmap(16, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor.fromRgbF(r, g, b))
    p.drawEllipse(3, 3, 10, 10)
    p.end()
    return QIcon(pm)


def open_remote_guide() -> str:
    """Open docs/janus-remote.html: in Janus's Chrome profile like every page Janus opens, or, when
    that profile doesn't exist on this PC (often the case on a remote PC), in the default browser.
    Returns how it was opened ("chrome", "default" or "missing")."""
    from ..config import remote_guide_path

    path = remote_guide_path()
    if not path.is_file():
        log.error("Janus Remote guide not found at %s", path)
        return "missing"
    try:
        from ..engine import chrome

        chrome.open_page(str(path))
        return "chrome"
    except Exception:
        log.info("opening the Janus Remote guide in the default browser instead", exc_info=True)
        os.startfile(str(path))  # noqa: S606  (a local HTML file we ship)
        return "default"


def exclude_from_capture(widget) -> None:
    """Keep Janus's own windows out of screenshots (Windows 10 2004+)."""
    import ctypes

    WDA_EXCLUDEFROMCAPTURE = 0x11
    ctypes.windll.user32.SetWindowDisplayAffinity(int(widget.winId()), WDA_EXCLUDEFROMCAPTURE)


class CubeWindow(QWidget):
    def __init__(self, hub) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.hub = hub
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(SIZE, SIZE)
        self.setWindowTitle("Janus")

        self.settings = QSettings("Janus", "Janus")
        self._drag: QPoint | None = None
        self._restore_position()

        dpr = self.screen().devicePixelRatio() if self.screen() else 1.0
        self.px = int(SIZE * min(dpr, 2.0))
        try:
            self.renderer: CubeRenderer | None = CubeRenderer(self.px)
        except Exception:
            log.exception("OpenGL cube unavailable; using a simple fallback drawing")
            self.renderer = None

        p = STATES["idle"]
        self.cur = dict(c=list(p["c"]), spin=p["spin"], int=p["int"], bolt=0.0, flow=p["flow"], mix=0.0)
        self.hue, self.hue_to, self.hue_next = random.random(), random.random(), 0.0
        self.tumble = Tumble()
        self.tm, self.last = 3.0, time.perf_counter()
        self.frame = QImage()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(STATES["idle"]["ms"])
        hub.changed.connect(self._on_change)
        self._on_change()
        # Ends a keyboard-and-mouse takeover lease once Claude has been idle long enough.
        self.lease_timer = QTimer(self)
        self.lease_timer.timeout.connect(hub.check_lease)
        self.lease_timer.start(1000)
        exclude_from_capture(self)

    # ---------- animation ----------
    def _on_change(self) -> None:
        self.setToolTip(self.hub.describe())
        self.timer.setInterval(STATES[self.hub.state()]["ms"])

    def _tick(self) -> None:
        now = time.perf_counter()
        dt, self.last = min(now - self.last, 0.1), now
        state = self.hub.state()
        tgt = STATES[state]
        if state != getattr(self, "_shown", None):  # "active" ends by time, not by a signal
            self._shown = state
            self._on_change()
        e = 1 - math.exp(-dt * 4)
        for i in range(3):
            self.cur["c"][i] += (tgt["c"][i] - self.cur["c"][i]) * e
        for k in ("spin", "int", "bolt", "flow"):
            self.cur[k] += (tgt[k] - self.cur[k]) * e
        self.cur["mix"] += (tgt.get("mix", 0.0) - self.cur["mix"]) * e
        if now >= self.hue_next:  # a new random set of colours inside every 1-2 s
            self.hue_to = self.hue + random.uniform(0.25, 0.75)
            self.hue_next = now + random.uniform(1.0, 2.0)
        self.hue += (self.hue_to - self.hue) * (1 - math.exp(-dt * 2.5)) + dt * 0.03
        orient = self.tumble.step(dt, self.cur["spin"], steady=self.hub.working())
        self.tm += dt * self.cur["flow"]
        breathe = 1 + 0.08 * math.sin(now * (1.5 + self.cur["bolt"] * 4))
        if state == "help":  # a strong pulse so "Claude needs you" gets noticed
            breathe = 1 + 0.3 * math.sin(now * 4)
        if self.renderer:
            self.frame = self.renderer.render(
                time=self.tm, orient=orient, intensity=self.cur["int"] * breathe,
                bolt=self.cur["bolt"], bolt_t=now * 20, color=tuple(self.cur["c"]),
                colours=self.cur["mix"], hue=self.hue % 1.0,
            )
            self.frame.setDevicePixelRatio(self.px / SIZE)
        self.update()

    def snapshot(self) -> QImage:
        return self.frame

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.renderer and not self.frame.isNull():
            p.drawImage(self.rect(), self.frame)
            return
        # Fallback: a glowing dot in the state colour.
        r, g, b = (int(v * 255) for v in self.cur["c"])
        grad = QRadialGradient(self.rect().center(), SIZE / 2)
        grad.setColorAt(0, QColor(255, 255, 255, 230))
        grad.setColorAt(0.25, QColor(r, g, b, 200))
        grad.setColorAt(1, QColor(r, g, b, 0))
        p.setBrush(grad)
        p.setPen(Qt.NoPen)
        p.drawEllipse(self.rect())

    # ---------- dragging ----------
    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton:
            self._drag = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, ev) -> None:
        if self._drag is not None and ev.buttons() & Qt.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton and self._drag is not None:
            self._drag = None
            self.settings.setValue("pos", self.pos())

    def mouseDoubleClickEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton:
            open_agent(self.hub)

    def _restore_position(self) -> None:
        pos = self.settings.value("pos")
        screens = QApplication.screens()
        if isinstance(pos, QPoint) and any(
            s.availableGeometry().contains(pos + QPoint(SIZE // 2, SIZE // 2)) for s in screens
        ):
            self.move(pos)
            return
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.right() - SIZE - 24, area.bottom() - SIZE - 24)

    # ---------- menu ----------
    def build_menu(self, parent=None) -> QMenu:
        m = QMenu(parent)
        warm_up()  # once per run: loads UI Automation for the session list in the background
        agent = QAction("Open Claude coordinator (projects)", m)
        agent.triggered.connect(lambda: open_agent(self.hub))
        project_menu = self._projects_menu(m)
        take_back = QAction("Take back control (keyboard and mouse)", m)  # only while a lease is on
        take_back.triggered.connect(self.hub.take_back)
        stop = QAction("Stop the AI agent now (F10)", m)
        stop.triggered.connect(lambda: self.hub.kill("menu"))
        resume = QAction("Resume", m)
        resume.triggered.connect(self.hub.resume)
        logs = QAction("Open log folder", m)
        logs.triggered.connect(lambda: os.startfile(LOG_DIR))
        show = QAction("Show / hide cube", m)
        show.triggered.connect(lambda: self.setVisible(not self.isVisible()))
        quit_ = QAction("Quit Janus", m)
        quit_.triggered.connect(QApplication.quit)
        reader_menu = self._reader_menu(m)
        meet_menu = self._meet_menu(m)
        wt = getattr(self.hub, "watch", None)
        watch = QAction("Watch with me", m)  # the window used last before the cube = the video
        if wt is not None:
            watch.triggered.connect(lambda: wt.toggle())
        watched = self._watched_menu(m)
        remote_menu = self._remote_menu(m)
        rd = getattr(self.hub, "reader", None)
        stop_reading = QAction("Stop reading aloud", m)
        pause_reading = QAction("Pause reading aloud", m)  # becomes "Resume ..." while paused
        if rd is not None:
            stop_reading.triggered.connect(rd.stop)
            pause_reading.triggered.connect(lambda: rd.toggle())
        shown: list[QAction] = []  # the session lines currently in the menu

        def refresh() -> None:
            lease = self.hub.lease_info()
            take_back.setVisible(lease is not None)
            if lease is not None:
                who = (lease["project"] or "the AI agent").replace("&", "&&")
                take_back.setText(f"Take back control ({who} has your keyboard and mouse)")
            stop.setEnabled(not self.hub.stopped)
            resume.setEnabled(self.hub.stopped)
            rs = rd.status() if rd is not None else {"speaking": False, "paused": False}
            stop_reading.setVisible(rs["speaking"])
            pause_reading.setVisible(rs["speaking"])
            pause_reading.setText("Resume reading aloud" if rs["paused"] else "Pause reading aloud")
            watch.setVisible(wt is not None)
            if wt is not None:
                watch.setText(wt.menu_label().replace("&", "&&"))
            self._fill_sessions(m, shown, sessions_end)
            projects.refresh()  # in the background; ready by the time the submenu is opened

        m.aboutToShow.connect(refresh)
        m.addAction(agent)
        m.addMenu(project_menu)
        m.addAction(watch)
        m.addSeparator()
        sessions_end = m.addSeparator()  # the open sessions go just above this line
        for a in (take_back, stop, resume, pause_reading, stop_reading):
            m.addAction(a)
        m.addSeparator()
        if reader_menu is not None:
            m.addMenu(reader_menu)
        if meet_menu is not None:
            m.addMenu(meet_menu)
        if watched is not None:
            m.addMenu(watched)
        if remote_menu is not None:
            m.addMenu(remote_menu)
        for a in (logs, show):
            m.addAction(a)
        m.addSeparator()
        m.addAction(quit_)
        return m

    def _fill_sessions(self, menu: QMenu, shown: list, before: QAction) -> None:
        """List the open Claude sessions (waiting for you first); clicking one brings it to the
        front. Rebuilt every time the menu opens, so it is always current."""
        for a in shown:
            menu.removeAction(a)
            a.deleteLater()
        shown.clear()
        try:
            sessions = list_sessions()
        except Exception:
            log.exception("could not list Claude sessions")
            sessions = []
        waiting = sum(s["state"] == "waiting" for s in sessions)
        head = QAction(f"Claude sessions: {len(sessions)} open, {waiting} waiting for you"
                       if sessions else "No Claude sessions open", menu)
        head.setEnabled(False)
        items = [head]
        for s in sessions:
            status = "waiting for you" if s["state"] == "waiting" else "working"
            label = f'{s["task"][:70]}  —  {status}'.replace("&", "&&")  # & would be a shortcut key
            a = QAction(_dot(s["state"]), label, menu)
            a.triggered.connect(lambda _=False, s=s: focus_session(s))
            items.append(a)
        for a in items:
            menu.insertAction(before, a)
        shown.extend(items)

    def _projects_menu(self, parent) -> QMenu:
        """Open Claude in project: one entry per folder in PROJECTS_DIR (the root itself is the
        coordinator entry above it).
        Shows the last known list at once; a fresh read runs in the background each time the menu
        opens, and the open submenu updates itself when it comes in."""
        sub = QMenu("Open Claude in project", parent)
        seen = {"version": -1}
        poll = QTimer(sub)
        poll.setInterval(250)

        def fill() -> None:
            seen["version"] = projects.version
            self._fill_projects(sub)

        def check() -> None:
            if projects.version != seen["version"]:
                fill()

        def show() -> None:
            projects.refresh()
            fill()
            poll.start()

        poll.timeout.connect(check)
        sub.aboutToShow.connect(show)
        sub.aboutToHide.connect(poll.stop)
        return sub

    def _fill_projects(self, sub: QMenu) -> None:
        sub.clear()
        state, names = projects.snapshot()
        if state != "ok" or not names:
            line = QAction({"unknown": "Looking for projects…", "missing": "Projects folder not found"}
                           .get(state, "No project folders yet"), sub)
            line.setEnabled(False)
            sub.addAction(line)
        for n in names:
            a = QAction(n[:80].replace("&", "&&"), sub)  # & would be a shortcut key
            if launchable(n):
                a.triggered.connect(lambda _=False, n=n: open_project(n, self.hub))
            else:
                a.setEnabled(False)
                a.setText(a.text() + "  (name has ; \" or \\, can't be opened)")
            sub.addAction(a)

    def _reader_menu(self, parent) -> QMenu | None:
        """Read aloud submenu (the voice behind the Chrome extension's right-click items):
        status, pause / resume, stop, speed and voice. Rebuilt each time it opens."""
        rd = getattr(self.hub, "reader", None)
        if rd is None:
            return None
        from ..reader import SPEEDS

        sub = QMenu("Read aloud (Chrome)", parent)

        def fill() -> None:
            sub.clear()
            st = rd.status()
            line = QAction(rd.status_line()[:110], sub)
            line.setEnabled(False)
            sub.addAction(line)
            pause = QAction("Resume reading" if st["paused"] else "Pause reading", sub)
            pause.setEnabled(st["speaking"])
            pause.triggered.connect(lambda: rd.toggle())
            sub.addAction(pause)
            stop = QAction("Stop reading", sub)
            stop.setEnabled(st["speaking"])
            stop.triggered.connect(rd.stop)
            sub.addAction(stop)
            sub.addSeparator()
            speeds = QActionGroup(sub)
            for label, rate in SPEEDS:
                a = QAction(f"Speed: {label}", sub, checkable=True)
                a.setChecked(st["rate"] == rate)
                a.setActionGroup(speeds)
                a.triggered.connect(lambda _=False, r=rate: rd.set_rate(r))
                sub.addAction(a)
            if st["voices"]:
                sub.addSeparator()
                voices = QActionGroup(sub)
                for name in st["voices"]:
                    short = name.split(" - ")[0].replace("Microsoft ", "").replace(" Desktop", "")
                    a = QAction(f"Voice: {short}", sub, checkable=True)
                    a.setChecked(name == st["voice"])
                    a.setActionGroup(voices)
                    a.triggered.connect(lambda _=False, n=name: rd.set_voice(n))
                    sub.addAction(a)

        sub.aboutToShow.connect(fill)
        fill()
        return sub

    def _meet_menu(self, parent) -> QMenu | None:
        """Meet notes submenu: what is being saved, on/off, the latest transcripts."""
        mt = getattr(self.hub, "meetings", None)
        if mt is None:
            return None
        from ..engine import procenv
        from ..meetings import MEET_DIR

        sub = QMenu("Meet notes (captions)", parent)

        def fill() -> None:
            sub.clear()
            line = QAction(mt.status_line()[:110].replace("&", "&&"), sub)
            line.setEnabled(False)
            sub.addAction(line)
            on = QAction("Save Meet captions for notes", sub, checkable=True)
            on.setChecked(mt.status()["enabled"])
            on.toggled.connect(mt.set_enabled)
            sub.addAction(on)
            sub.addSeparator()
            for r in mt.recent():
                a = QAction(r["label"][:100].replace("&", "&&"), sub)
                a.triggered.connect(lambda _=False, p=r["file"]: procenv.popen(["notepad.exe", p]))
                sub.addAction(a)
            folder = QAction("Open transcripts folder", sub)
            folder.triggered.connect(lambda: procenv.shell_open(str(MEET_DIR)))
            folder.setEnabled(MEET_DIR.exists())
            sub.addAction(folder)

        sub.aboutToShow.connect(fill)
        fill()
        return sub

    def _watched_menu(self, parent) -> QMenu | None:
        """Watch with me: what is being watched, and the latest videos (watch.md opens in Notepad)."""
        wt = getattr(self.hub, "watch", None)
        if wt is None:
            return None
        from ..engine import procenv
        from ..watch import WATCH_DIR

        sub = QMenu("Watched videos", parent)

        def fill() -> None:
            sub.clear()
            line = QAction(wt.status_line()[:110].replace("&", "&&"), sub)
            line.setEnabled(False)
            sub.addAction(line)
            sub.addSeparator()
            for r in wt.recent():
                a = QAction(r["label"][:100].replace("&", "&&"), sub)
                a.triggered.connect(lambda _=False, p=r["file"]: procenv.popen(["notepad.exe", p]))
                sub.addAction(a)
            folder = QAction("Open watched videos folder", sub)
            folder.triggered.connect(lambda: procenv.shell_open(str(WATCH_DIR)))
            folder.setEnabled(WATCH_DIR.exists())
            sub.addAction(folder)

        sub.aboutToShow.connect(fill)
        fill()
        return sub

    def _remote_menu(self, parent) -> QMenu | None:
        """Remote access (Janus Remote): let an AI agent on the main PC control this PC through the SSH tunnel.
        Status, on/off, unattended on/off, the token (copy / show / new)."""
        ra = getattr(self.hub, "remote", None)
        if ra is None:
            return None
        from ..config import REMOTE_TOKEN_FILE, SETTINGS_FILE
        from ..engine import procenv

        sub = QMenu("Remote access", parent)

        def copy_token() -> None:
            QApplication.clipboard().setText(ra.token)
            self.hub.notify.emit("Remote token copied",
                                 "Paste it into the token file on the main PC (README, Remote PC).")

        def renew() -> None:
            ra.renew_token()
            copy_token()

        def fill() -> None:
            sub.clear()
            line = QAction(ra.status_line()[:140].replace("&", "&&"), sub)
            line.setEnabled(False)
            sub.addAction(line)
            guide = QAction("How to use Janus Remote…", sub)
            guide.triggered.connect(open_remote_guide)
            sub.addAction(guide)
            if ra.listen_error:
                err = QAction(ra.listen_error[:140].replace("&", "&&"), sub)
                err.setEnabled(False)
                sub.addAction(err)
            on = QAction("Allow remote control of this PC (SSH tunnel)", sub, checkable=True)
            on.setChecked(ra.enabled)
            on.toggled.connect(ra.set_enabled)
            sub.addAction(on)
            un = QAction("Unattended: no Continue card for remote sessions", sub, checkable=True)
            un.setChecked(ra.unattended)
            un.setEnabled(ra.enabled)
            un.toggled.connect(ra.set_unattended)
            sub.addAction(un)
            if ra.taken_back:
                again = QAction("Allow remote control again (keyboard and mouse)", sub)
                again.triggered.connect(ra.allow_again)
                sub.addAction(again)
            sub.addSeparator()
            cp = QAction("Copy remote token", sub)
            cp.triggered.connect(copy_token)
            sub.addAction(cp)
            show = QAction("Show remote token file", sub)
            show.triggered.connect(lambda: procenv.popen(["notepad.exe", str(REMOTE_TOKEN_FILE)]))
            sub.addAction(show)
            new = QAction("New remote token (the main PC must get the new one)", sub)
            new.triggered.connect(renew)
            sub.addAction(new)
            cfg = QAction("Edit settings (droplet address, key)…", sub)
            cfg.triggered.connect(lambda: procenv.popen(["notepad.exe", str(SETTINGS_FILE)]))
            sub.addAction(cfg)

        sub.aboutToShow.connect(fill)
        fill()
        return sub

    def contextMenuEvent(self, ev) -> None:
        self.build_menu(self).exec(ev.globalPos())
