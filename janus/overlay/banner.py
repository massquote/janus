"""Banner across the top of the screen while an AI agent controls this PC through Janus Remote.

Click-through (it never takes the mouse) and left out of screenshots (so the agent's pictures of the
screen don't show it), but anyone looking at this PC sees it.
"""

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

TEXT = "Janus Remote is controlling this PC — press F10 to stop"


class RemoteBanner(QWidget):
    def __init__(self, hub) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.hub = hub
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.label = QLabel(TEXT)
        self.label.setStyleSheet("color:#ffe2b0; font-family:'Segoe UI'; font-size:11pt; "
                                 "font-weight:600;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 8, 18, 8)
        lay.addWidget(self.label)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        from .window import exclude_from_capture

        exclude_from_capture(self)

    def refresh(self) -> None:
        ra = getattr(self.hub, "remote", None)
        show = bool(ra is not None and ra.active() and not self.hub.stopped)
        if show and not self.isVisible():
            self.adjustSize()
            area = QApplication.primaryScreen().geometry()
            self.move(area.center().x() - self.width() // 2, area.top() + 6)
            self.show()
            self.raise_()
        elif not show and self.isVisible():
            self.hide()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        p.fillPath(path, QColor(40, 22, 6, 230))
        p.setPen(QPen(QColor("#ffb547"), 2))
        p.drawPath(path)
