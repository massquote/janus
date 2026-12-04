"""Start Janus: double-click the desktop shortcut, or `uv run janus` for a console with logs."""

import logging
import socket
import sys
import threading

from . import audit
from .config import HOST, LOG_DIR, PORT

log = logging.getLogger("janus")


def _already_running() -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex((HOST, PORT)) == 0


def _fix_windowless_streams() -> None:
    # Launched without a console (janusw.exe), stdout/stderr are None; send them to a file.
    if sys.stdout is None or sys.stderr is None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        f = open(LOG_DIR / "janus-console.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


def main() -> None:
    _fix_windowless_streams()
    audit.setup()

    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv)
    app.setApplicationName("Janus")
    app.setQuitOnLastWindowClosed(False)

    if _already_running():
        QMessageBox.information(None, "Janus", "Janus is already running.")
        return

    from . import killswitch, server
    from .overlay.card import PermissionCard
    from .overlay.tray import Tray
    from .overlay.window import CubeWindow
    from .state import Hub

    hub = Hub()
    from .reader import Reader

    hub.reader = Reader(hub)
    from .meetings import Meetings

    hub.meetings = Meetings(hub)
    from .watch import WatchWithMe

    hub.watch = WatchWithMe(hub)
    from .remote import RemoteAccess

    hub.remote = RemoteAccess(hub)  # off unless switched on in the menu (README, Remote PC)
    app.aboutToQuit.connect(hub.remote.shutdown)
    server.attach(hub)
    threading.Thread(target=server.run, name="janus-mcp", daemon=True).start()
    killswitch.start(hub)

    cube = CubeWindow(hub)
    card = PermissionCard(hub, cube)  # noqa: F841  (kept alive for the app's lifetime)
    from .overlay.banner import RemoteBanner

    banner = RemoteBanner(hub)  # noqa: F841  ("Janus Remote is controlling this PC")
    tray = Tray(hub, cube)
    tray.show()
    cube.show()
    log.info("Janus ready. Press F10 anywhere to cut the AI agent off.")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
