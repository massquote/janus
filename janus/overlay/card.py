"""Janus's card beside the cube: permission (a session not in auto mode wants control), takeover
(an AI agent wants your keyboard and mouse), guard, trade and "your AI agent needs you" (need_user)."""

import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

WIDTH = 320
AMBER = "#ffb547"
VIOLET = "#c75cff"  # "Claude needs you" (need_user) cards

STYLE = f"""
QLabel {{ color: #dbe7f5; font-family: 'Segoe UI'; font-size: 10pt; }}
QLabel#title {{ color: {AMBER}; font-size: 11pt; font-weight: 600; }}
QLabel#muted {{ color: #8597ad; font-size: 9pt; }}
QLabel#detail {{ color: #b8f0ff; font-family: Consolas; font-size: 9pt; }}
QPushButton {{
  font-family: 'Segoe UI'; font-size: 9.5pt; color: #dbe7f5; background: #16202f;
  border: 1px solid #2a3a50; border-radius: 6px; padding: 6px 10px;
}}
QPushButton:hover {{ border-color: #5fd4ff; }}
QPushButton#allow {{ background: #5fd4ff; color: #071018; border-color: #5fd4ff; font-weight: 600; }}
QPushButton#deny:hover {{ border-color: #ff5d6c; color: #ff8a95; }}
"""


def _esc(text: str) -> str:
    """Folder and tool names go into rich text; keep < and & literal."""
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class PermissionCard(QWidget):
    def __init__(self, hub, cube) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.hub, self.cube = hub, cube
        self.req = None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedWidth(WIDTH)
        self.setStyleSheet(STYLE)

        self.title = QLabel("An AI agent wants to use Janus", objectName="title")
        self.who = QLabel(wordWrap=True)
        self.detail = QLabel(wordWrap=True, objectName="detail")
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.countdown = QLabel(objectName="muted")

        once = QPushButton("Allow once")
        session = QPushButton("Allow this session", objectName="allow")
        deny = QPushButton("Deny", objectName="deny")
        self.session_btn, self.once_btn, self.deny_btn = session, once, deny
        once.clicked.connect(lambda: self._answer("once"))
        session.clicked.connect(lambda: self._answer("session"))
        deny.clicked.connect(lambda: self._answer("deny"))
        for b in (once, session, deny):
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        buttons.addWidget(deny)
        buttons.addStretch(1)
        buttons.addWidget(once)
        buttons.addWidget(session)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)
        for w in (self.title, self.who, self.detail, self.countdown):
            lay.addWidget(w)
        lay.addSpacing(4)
        lay.addLayout(buttons)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        hub.asks_changed.connect(self.refresh)
        from .window import exclude_from_capture

        exclude_from_capture(self)

    def refresh(self) -> None:
        req = self.hub.first_pending()
        self.req = req
        if req is None:
            self.hide()
            self.timer.stop()
            return
        self.session_btn.setVisible(req.kind not in ("trade", "help", "takeover"))
        self.once_btn.setStyleSheet("")
        self.session_btn.setStyleSheet("")
        self.once_btn.setText("Allow once")
        self.deny_btn.setText("Deny")
        self.title.setStyleSheet("")
        self.detail.setStyleSheet("")
        if req.kind == "help":
            self.title.setText("Halted: your AI agent needs you")
            self.title.setStyleSheet(f"color:{VIOLET};")
            where = f" in <b>{req.tool}</b>" if req.tool else ""
            self.who.setText(f"The AI agent is stuck{where} and is waiting for you."
                             "<br><span style='color:#8597ad'>Do this, then click Done. "
                             "It carries on by itself.</span>")
            self.detail.setText(req.detail[:900])
            self.detail.setStyleSheet("color:#f0e6ff; font-family:'Segoe UI'; font-size:10.5pt;")
            self.once_btn.setText(req.labels[0])
            self.deny_btn.setText(req.labels[1])
            self.once_btn.setStyleSheet(
                f"background:{VIOLET};color:#0d0716;border-color:{VIOLET};font-weight:600;")
        elif req.kind == "takeover":
            self.title.setText("An AI agent wants to use your keyboard and mouse")
            short = f" <span style='color:#8597ad'>(session {req.session[:8]})</span>" if req.session else ""
            self.who.setText(
                f"The AI agent in <b>{_esc(req.project) or 'an unknown folder'}</b>{short} wants to take over "
                f"your keyboard and mouse, starting with <b>{_esc(req.tool)}</b>."
                "<br><span style='color:#8597ad'>Take your hands off the keyboard and mouse, then "
                "click Continue. Get them back any time: F10, or right-click the cube → "
                "Take back control.</span>"
            )
            lines = []
            if req.detail:
                lines.append(f"Target: {req.detail}")
            if req.where:
                lines.append(f"Window in front: {req.where}")
            self.detail.setText("\n".join(lines)[:400] or "No target window given")
            self.once_btn.setText(req.labels[0])
            self.deny_btn.setText(req.labels[1])
            self.once_btn.setStyleSheet(
                "background:#5fd4ff;color:#071018;border-color:#5fd4ff;font-weight:600;")
        elif req.kind == "trade":
            self.title.setText(req.tool)  # e.g. "Trade plan: SELL GBPUSD"
            self.who.setText("<span style='color:#8597ad'>The AI agent proposes this. Nothing is sent unless you "
                             "click the button. The MT4 EA still checks its limits.</span>")
            self.detail.setText(req.detail[:900])
            self.once_btn.setText(req.labels[0] if req.labels else "Yes")
            self.deny_btn.setText(req.labels[1] if req.labels else "No")
            self.once_btn.setObjectName("allow")
            self.once_btn.setStyleSheet("background:#ffb547;color:#071018;border-color:#ffb547;font-weight:600;")
        elif req.kind == "guard":
            self.title.setText("Janus guard: allow an exception?")
            self.who.setText(
                "The guard blocked this in a <b>protected app</b> (MetaTrader).<br>"
                "<span style='color:#8597ad'>Allow it only if you asked for it. "
                "The guard switches back on by itself afterwards.</span>"
            )
            self.detail.setText(req.detail[:400])
            self.session_btn.setText("Allow 2 minutes")
        else:
            self.title.setText("An AI agent wants to use Janus")
            self.session_btn.setText("Allow this session")
            mode = {"default": "normal", "acceptEdits": "accept edits", "plan": "plan"}.get(req.mode, req.mode)
            self.who.setText(
                f"Session in <b>{req.project or 'unknown folder'}</b> wants to run "
                f"<b>{req.tool}</b>.<br><span style='color:#8597ad'>Agent mode: {mode} "
                f"(not auto, so Janus asks)</span>"
            )
            detail = req.detail if req.detail not in ("", "{}") else "no arguments"
            self.detail.setText(detail[:300])
        self._tick()
        self.timer.start(500)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()

    def _tick(self) -> None:
        if not self.req:
            return
        left = max(0, int(self.req.timeout - (time.time() - self.req.created)))
        n = len(self.hub.pending)
        more = f" · {n - 1} more waiting" if n > 1 else ""
        if self.req.kind == "help":
            self.countdown.setText(f"The agent waits {left // 60}:{left % 60:02d} more · F10 stops the agent{more}")
        elif self.req.kind == "takeover":
            self.countdown.setText(f"Counts as Not now in {left} s · F10 stops the agent{more}")
        else:
            self.countdown.setText(f"Denies automatically in {left} s · F10 denies everything{more}")

    def _answer(self, decision: str) -> None:
        if self.req:
            self.hub.answer(self.req.id, decision)

    def _place(self) -> None:
        """Put the card beside the cube, on whichever side has room."""
        cube = self.cube.frameGeometry()
        screen = (self.cube.screen() or self.screen()).availableGeometry()
        x = cube.left() - self.width() - 8
        if x < screen.left():
            x = cube.right() + 8
        y = cube.center().y() - self.height() // 2
        y = max(screen.top() + 8, min(y, screen.bottom() - self.height() - 8))
        self.move(x, y)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        p.fillPath(path, QColor(10, 15, 24, 242))
        kind = self.req.kind if self.req is not None else ""
        color = VIOLET if kind == "help" else AMBER
        p.setPen(QPen(QColor(color), 2.5 if kind == "help" else 1.5))
        p.drawPath(path)
