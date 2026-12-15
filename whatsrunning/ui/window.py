"""The main window: sidebar with the six sections and a live CPU/RAM meter, the pages, an update banner and a
short toast for finished exports. Changing the language rebuilds the pages in place."""

from __future__ import annotations

import sys
from typing import Callable, Optional

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QKeySequence, QLinearGradient, QPainter, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from .. import fmt, selfupdate, theme
from ..i18n import t
from .alerts_page import AlertsPage
from .base import GlassPanel, button, label, paint_backdrop
from .charts import Meter
from .icons import pixmap
from .overview import OverviewPage
from .processes import ProcessesPage
from .settings_page import SettingsPage
from .startup_page import StartupPage
from .state import LiveState
from .timeline import TimelinePage

SECTIONS = ("overview", "processes", "timeline", "alerts", "startup", "settings")
MOD = "⌘" if sys.platform == "darwin" else "Ctrl+"


class NavButton(QAbstractButton):
    """A sidebar item: icon, text, shortcut hint and an optional red badge. The active one is red glass."""

    def __init__(self, key: str, shortcut: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.key = key
        self.shortcut = shortcut
        self.badge = ""
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(40)
        self.setAttribute(Qt.WA_Hover)

    def sizeHint(self) -> QSize:
        return QSize(190, 40)

    def set_badge(self, text: str) -> None:
        if text != self.badge:
            self.badge = text
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        active = self.isChecked()
        if active:
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0.0, theme.color(theme.RED, 56))
            gradient.setColorAt(1.0, theme.color(theme.RED, 14))
            painter.setBrush(QBrush(gradient))
            painter.setPen(QPen(theme.color(theme.RED, 90), 1))
            painter.drawRoundedRect(rect, 10, 10)
        elif self.underMouse():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 13))
            painter.drawRoundedRect(rect, 10, 10)
        painter.drawPixmap(14, 12, pixmap(self.key, theme.RED if active else theme.MUTED, 16))
        painter.setFont(theme.sans(14, QFont.DemiBold if active else QFont.Normal))
        painter.setPen(QColor(theme.TEXT if active else theme.MUTED))
        painter.drawText(QRectF(40, 0, rect.width() - 80, rect.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        if self.badge:
            painter.setFont(theme.mono(11, QFont.DemiBold))
            width = max(20, painter.fontMetrics().horizontalAdvance(self.badge) + 14)
            pill = QRectF(rect.right() - width - 10, rect.center().y() - 10, width, 20)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.RED))
            painter.drawRoundedRect(pill, 10, 10)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(pill, Qt.AlignCenter, self.badge)
        elif self.underMouse() and self.shortcut:
            painter.setFont(theme.mono(10))
            painter.setPen(QColor(theme.DIM))
            painter.drawText(QRectF(rect.right() - 60, 0, 50, rect.height()), Qt.AlignVCenter | Qt.AlignRight,
                             self.shortcut)


class Sidebar(GlassPanel):
    selected = Signal(str)

    def __init__(self, icon_path: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, radius=20, strong=False)
        self.setFixedWidth(226)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 18, 14, 16)
        layout.setSpacing(4)
        brand = QHBoxLayout()
        logo = QLabel()
        image = QPixmap(icon_path)
        if not image.isNull():
            image.setDevicePixelRatio(2.0)
            logo.setPixmap(image.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setFixedSize(34, 34)
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label("WhatsRunning", 16, theme.TEXT, QFont.Bold))
        names.addWidget(label(t("app.tagline"), 11, theme.DIM))
        brand.addLayout(names)
        brand.addStretch(1)
        layout.addLayout(brand)
        layout.addSpacing(18)
        self.buttons: dict[str, NavButton] = {}
        for number, key in enumerate(SECTIONS, start=1):
            shortcut = f"{MOD}," if key == "settings" else f"{MOD}{number}"
            nav = NavButton(key, shortcut)
            nav.setText(t(f"nav.{key}"))
            nav.clicked.connect(lambda *_, k=key: self.selected.emit(k))
            layout.addWidget(nav)
            self.buttons[key] = nav
        layout.addStretch(1)
        self.cpu_text = label("", 11, theme.MUTED, mono=True)
        self.cpu_bar = Meter(theme.CPU, 4)
        self.ram_text = label("", 11, theme.MUTED, mono=True)
        self.ram_bar = Meter(theme.RAM, 4, warn=True)
        for widget in (self.cpu_text, self.cpu_bar, self.ram_text, self.ram_bar):
            layout.addWidget(widget)
        layout.addSpacing(6)
        self.status = label(t("sidebar.recording"), 11, theme.DIM)
        layout.addWidget(self.status)

    def set_active(self, key: str) -> None:
        for name, nav in self.buttons.items():
            nav.setChecked(name == key)

    def set_live(self, cpu: float, ram: float, ram_used: int, ram_total: int) -> None:
        self.cpu_text.setText(f"CPU {cpu:4.0f}%")
        self.cpu_bar.set_fraction(cpu / 100)
        self.ram_text.setText(f"RAM {ram:4.0f}%  {fmt.size(ram_used)} / {fmt.size(ram_total, 0)}")
        self.ram_bar.set_fraction(ram / 100)


class Banner(GlassPanel):
    self_update = Signal(str, str)  # "status" / "failed" / "quit", tekst (z wątku aktualizacji)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, radius=14, glow=theme.RED, glow_at=(0.0, 0.5), glow_alpha=60)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 10, 8)
        self.text = label("", 13, theme.TEXT, QFont.DemiBold)
        layout.addWidget(self.text, 1)
        self.release = None
        self.action = button(selfupdate.t("install"), self._open, primary=True, height=30)
        layout.addWidget(self.action)
        layout.addWidget(button(t("update.later"), self.hide, primary=False, height=30))
        self.self_update.connect(self._on_self_update)
        self.hide()

    def show_release(self, release) -> None:
        self.release = release
        if self.action.isEnabled():  # trwająca aktualizacja pokazuje swój postęp
            self.text.setText(t("update.banner", version=release.version))
        self.show()

    def _open(self) -> None:
        """Pobiera nową wersję, podmienia aplikację i uruchamia ją ponownie (bez możliwości: przeglądarka)."""
        if not self.release:
            return
        emit = self.self_update.emit
        if selfupdate.update_or_open(self.release, lambda url: QDesktopServices.openUrl(QUrl(url)),
                                     lambda text: emit("status", text), lambda: emit("quit", ""),
                                     on_failed=lambda text: emit("failed", text)):
            self.action.setEnabled(False)
        else:
            self.hide()

    def _on_self_update(self, kind: str, text: str) -> None:
        if kind == "quit":
            from PySide6.QtWidgets import QApplication
            QApplication.quit()
            return
        self.text.setText(text)
        if kind == "failed":
            self.action.setEnabled(True)


class Toast(GlassPanel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, radius=14, strong=True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        self.text = label("", 13, theme.TEXT)
        layout.addWidget(self.text)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_text(self, text: str) -> None:
        self.text.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2 + 113, parent.height() - self.height() - 24)
        self.show()
        self.raise_()
        self._timer.start(4000)


class MainWindow(QWidget):
    language_changed = Signal(str)
    check_updates = Signal()

    def __init__(self, live: LiveState, history, icon_path: str, on_rules: Callable[[], None],
                 on_rescan: Callable[[], None]) -> None:
        super().__init__()
        self.live = live
        self.history = history
        self.icon_path = icon_path
        self.on_rules = on_rules
        self.on_rescan = on_rescan
        self.section = "overview"
        self.quit_on_close = False
        self.setWindowTitle("WhatsRunning")
        self.setMinimumSize(1240, 780)
        self.resize(1320, 840)
        self._root = QHBoxLayout(self)
        self._root.setContentsMargins(12, 12, 12, 12)
        self._root.setSpacing(12)
        self._content: Optional[QWidget] = None
        self.toast = Toast(self)
        self.build()
        live.updated.connect(self._live)
        live.events_changed.connect(self._badges)
        for number, key in enumerate(SECTIONS[:-1], start=1):
            QShortcut(QKeySequence(f"Ctrl+{number}"), self, activated=lambda k=key: self.show_section(k))
        QShortcut(QKeySequence.Preferences, self, activated=lambda: self.show_section("settings"))
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.show_section("settings"))
        QShortcut(QKeySequence.Find, self, activated=self._find)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=lambda: self._export("json"))
        QShortcut(QKeySequence("Ctrl+Shift+E"), self, activated=lambda: self._export("csv"))

    def build(self) -> None:
        """(Re)creates the sidebar and pages, e.g. after a language change."""
        if self._content is not None:
            self._root.removeWidget(self._content)
            self._content.deleteLater()
        content = QWidget()
        row = QHBoxLayout(content)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.sidebar = Sidebar(self.icon_path)
        self.sidebar.selected.connect(self.show_section)
        row.addWidget(self.sidebar)
        right = QVBoxLayout()
        right.setSpacing(10)
        self.banner = Banner()
        right.addWidget(self.banner)
        self.stack = QStackedWidget()
        self.pages = {
            "overview": OverviewPage(self.live, self.history),
            "processes": ProcessesPage(self.live, self.history),
            "timeline": TimelinePage(self.live, self.history),
            "alerts": AlertsPage(self.live, self.history, self.on_rules),
            "startup": StartupPage(self.live),
            "settings": SettingsPage(self.live, self.history),
        }
        for key in SECTIONS:
            self.stack.addWidget(self.pages[key])
        self.pages["overview"].open_process.connect(self.open_process)
        self.pages["overview"].open_events.connect(lambda: self.show_section("alerts"))
        self.pages["timeline"].exported.connect(self.toast.show_text)
        self.pages["startup"].rescan.connect(self.on_rescan)
        self.pages["settings"].language_changed.connect(self.language_changed.emit)
        self.pages["settings"].check_updates.connect(self.check_updates.emit)
        right.addWidget(self.stack, 1)
        row.addLayout(right, 1)
        self._root.addWidget(content)
        self._content = content
        self.show_section(self.section)
        self._badges()
        self._live()

    def show_section(self, key: str) -> None:
        if key not in self.pages:
            return
        self.section = key
        self.sidebar.set_active(key)
        self.stack.setCurrentWidget(self.pages[key])
        if key == "alerts":
            self._seen_events = self.history.events(limit=1)
            self._badges()

    def highlight_settings(self) -> None:
        self.show_section("settings")
        self.pages["settings"].highlight()

    def open_process(self, key) -> None:
        self.show_section("processes")
        self.pages["processes"].select_process(key)

    def _find(self) -> None:
        self.show_section("processes")
        self.pages["processes"].focus_search()

    def _export(self, kind: str) -> None:
        self.show_section("timeline")
        self.pages["timeline"].export(kind)

    def _live(self) -> None:
        snap = self.live.snapshot
        if snap is None or not self.isVisible():
            return
        s = snap.sample
        self.sidebar.set_live(s.cpu, s.ram_percent, s.ram_used, s.ram_total)
        if self.live.startup:
            new = sum(1 for item in self.live.startup.items if self.pages["startup"].model.is_new(item))
            self.sidebar.buttons["startup"].set_badge(str(new) if new else "")

    def _badges(self) -> None:
        """Red badge on Alerts: events since the Alerts page was last opened."""
        seen = getattr(self, "_seen_events", None)
        last_seen = seen[0].id if seen else 0
        if self.section == "alerts":
            self.sidebar.buttons["alerts"].set_badge("")
            return
        newer = [e for e in self.history.events(limit=100) if e.id > last_seen]
        if seen is None:
            self._seen_events = self.history.events(limit=1)
            newer = []
        self.sidebar.buttons["alerts"].set_badge(str(len(newer)) if newer else "")

    def show_release(self, release) -> None:
        self.banner.show_release(release)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        paint_backdrop(painter, QRectF(self.rect()))

    def closeEvent(self, event) -> None:
        if self.quit_on_close or not self.live.settings.keep_running:
            event.accept()
            from PySide6.QtWidgets import QApplication
            QApplication.quit()
            return
        event.ignore()
        self.hide()
