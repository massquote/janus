"""Tray icon: same menu as the cube, plus notifications."""

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QSystemTrayIcon


class Tray(QSystemTrayIcon):
    def __init__(self, hub, cube) -> None:
        super().__init__()
        self.hub, self.cube = hub, cube
        self.setContextMenu(cube.build_menu())
        self.activated.connect(self._on_click)
        hub.changed.connect(lambda: self.setToolTip(hub.describe()))
        hub.notify.connect(lambda title, msg: self.showMessage(title, msg))
        self.setToolTip(hub.describe())
        self._icon_timer = QTimer(self)
        self._icon_timer.timeout.connect(self._refresh_icon)
        self._icon_timer.start(1000)
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        img = self.cube.snapshot()
        if not img.isNull():
            self.setIcon(QIcon(QPixmap.fromImage(img).scaled(64, 64)))
        elif self.icon().isNull():
            self.setIcon(QIcon.fromTheme("computer"))

    def _on_click(self, reason) -> None:
        if reason == QSystemTrayIcon.DoubleClick:
            self.cube.setVisible(not self.cube.isVisible())
