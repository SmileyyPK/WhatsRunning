"""Starting WhatsRunning: one copy per user (a second start brings the window forward), the tray / menu bar icon,
notifications, the update check and the SmileyyHub start options.

    WhatsRunning                    the window
    WhatsRunning --settings         the window, on Settings (SmileyyHub's "Settings" button)
    WhatsRunning --language en|pl   use and save this language
    WhatsRunning --background       no window: keep recording from the tray (used by "Launch at login")
"""

from __future__ import annotations

import getpass
import os
import sys
import time
from typing import Optional, Sequence

from . import APP_NAME, REPO, __version__, hub, i18n, paths, selfupdate, theme, updates
from .settings import Settings

SERVER = "WhatsRunning-" + "".join(ch for ch in getpass.getuser() if ch.isalnum())
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png")
NOTIFY_GAP = 8.0     # seconds between two notifications, so a burst of alerts does not flood the screen


class Controller:
    """Owns everything that outlives the window: settings, history, the collector thread and the tray icon."""

    def __init__(self, app, settings: Settings, background: bool) -> None:
        from PySide6.QtCore import QObject, Signal
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QMenu, QSystemTrayIcon

        from .engine.history import History
        from .monitor import Monitor
        from .ui.state import LiveState

        self.app = app
        self.settings = settings
        self.history = History(paths.history_path())
        self.live = LiveState(settings)
        self.monitor = Monitor(settings, self.history)
        self.window = None
        self._last_notice = 0.0

        class Bridge(QObject):          # carries the update result from its thread to the UI thread
            release = Signal(object, object)

        self.bridge = Bridge()
        self.bridge.release.connect(self._on_release)
        collector = self.monitor.collector
        collector.snapshot.connect(self.live.add)
        collector.snapshot.connect(self._notify)
        collector.startup.connect(self.live.set_startup)

        self.tray = QSystemTrayIcon(QIcon(ICON))
        self.tray.setToolTip("WhatsRunning")
        menu = QMenu()
        self.menu_open = menu.addAction(i18n.t("tray.open"), self.show_window)
        self.menu_stats = menu.addAction("")
        self.menu_stats.setEnabled(False)
        menu.addSeparator()
        menu.addAction(i18n.t("tray.quit"), self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_clicked)
        self.tray.show()
        self._menu = menu
        self.live.updated.connect(self._tray_stats)
        app.aboutToQuit.connect(self.shutdown)
        self.monitor.start()
        if not background:
            self.show_window()
        if updates.auto_check_allowed():
            updates.check_in_background(REPO, APP_NAME, __version__, self.bridge.release.emit, delay=5)

    # --- window --------------------------------------------------------------------------------------------

    def ensure_window(self):
        if self.window is None:
            from .ui.window import MainWindow
            self.window = MainWindow(self.live, self.history, ICON, self._rules_changed,
                                     self.monitor.collector.request_startup_scan)
            self.window.language_changed.connect(self.set_language)
            self.window.check_updates.connect(self.check_updates)
        return self.window

    def show_window(self, section: Optional[str] = None) -> None:
        window = self.ensure_window()
        if section == "settings":
            window.highlight_settings()
        window.showNormal()
        window.raise_()
        window.activateWindow()

    def set_language(self, code: str) -> None:
        self.settings.language = code
        self.settings.save()
        i18n.set_language(code)
        self.menu_open.setText(i18n.t("tray.open"))
        self._menu.actions()[-1].setText(i18n.t("tray.quit"))
        if self.window:
            self.window.build()
            self.window.show_section("settings")

    def _tray_clicked(self, reason) -> None:
        from PySide6.QtWidgets import QSystemTrayIcon
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) and sys.platform.startswith("win"):
            self.show_window()

    def _tray_stats(self) -> None:
        snap = self.live.snapshot
        if snap is None:
            return
        s = snap.sample
        text = i18n.t("tray.stats", cpu=f"{s.cpu:.0f}", ram=f"{s.ram_percent:.0f}")
        self.menu_stats.setText(text)
        self.tray.setToolTip(f"WhatsRunning · {text}")

    # --- collector -----------------------------------------------------------------------------------------

    def _rules_changed(self) -> None:
        self.monitor.collector.update_rules(self.settings.rules)

    def _notify(self, snap) -> None:
        if not self.settings.notifications or not snap.events:
            return
        from .ui.overview import describe_event
        now = time.time()
        if now - self._last_notice < NOTIFY_GAP:
            return
        shown = [e for e in snap.events if e.kind in ("alert", "spike", "startup_new")]
        if not shown:
            return
        self._last_notice = now
        title = i18n.t(f"notify.{shown[0].kind}")
        text = describe_event(shown[0], html=False, divisor=self.live.cpu_divisor)
        if len(shown) > 1:
            text += "\n" + i18n.t("notify.more", count=len(shown) - 1)
        self.tray.showMessage(title, text, self.tray.icon(), 8000)

    # --- updates -------------------------------------------------------------------------------------------

    def check_updates(self) -> None:
        window = self.ensure_window()
        window.pages["settings"].set_update_status(i18n.t("update.checking"))

        def done(release, error) -> None:
            self.bridge.release.emit(release, error or "manual-ok")

        updates.check_in_background(REPO, APP_NAME, __version__, done)

    def _on_release(self, release, error) -> None:
        if release is not None:
            self.ensure_window().show_release(release)
            if self.window:
                self.window.pages["settings"].set_update_status(i18n.t("update.banner", version=release.version))
            return
        if self.window and error:
            text = i18n.t("update.latest", version=__version__) if error == "manual-ok" else error
            self.window.pages["settings"].set_update_status(text)

    # --- quitting ------------------------------------------------------------------------------------------

    def quit(self) -> None:
        if self.window:
            self.window.quit_on_close = True
        self.app.quit()

    def shutdown(self) -> None:
        self.monitor.stop()
        self.tray.hide()
        self.history.close()


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = hub.parse(list(argv) if argv is not None else sys.argv[1:])
    background = "--background" in args.rest
    if "--version" in args.rest:
        print(f"WhatsRunning {__version__}")
        return 0
    settings = Settings.load()
    if args.language:
        settings.language = args.language
        settings.save()
    i18n.set_language(settings.language)
    selfupdate.language = i18n.language

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("WhatsRunning")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Smileyy")
    app.setQuitOnLastWindowClosed(False)   # the tray keeps watching

    socket = QLocalSocket()
    socket.connectToServer(SERVER)
    if socket.waitForConnected(300):  # already running: bring that window forward instead
        if not background:
            socket.write(b"settings" if args.settings else b"show")
            socket.waitForBytesWritten(300)
        socket.disconnectFromServer()
        return 0

    theme.apply(app)
    app.setWindowIcon(QIcon(ICON))
    controller = Controller(app, settings, background and not args.settings)

    server = QLocalServer()
    QLocalServer.removeServer(SERVER)
    if server.listen(SERVER):
        def on_connection() -> None:
            client = server.nextPendingConnection()
            client.waitForReadyRead(300)
            command = bytes(client.readAll())
            controller.show_window("settings" if command.startswith(b"settings") else None)
            client.disconnectFromServer()
        server.newConnection.connect(on_connection)
    controller._server = server

    def on_state(state) -> None:   # macOS: clicking the Dock icon while the window is hidden shows it again
        from PySide6.QtCore import Qt
        if state == Qt.ApplicationActive and (controller.window is None or not controller.window.isVisible()):
            if time.monotonic() - started > 2:
                controller.show_window()
    started = time.monotonic()
    if sys.platform == "darwin":
        app.applicationStateChanged.connect(on_state)

    if args.settings:
        QTimer.singleShot(0, lambda: controller.show_window("settings"))
    return app.exec()
