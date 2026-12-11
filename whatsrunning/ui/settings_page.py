"""Settings: language, how often to sample, how CPU is counted, how long to keep history, notifications,
running in the background, launch at login and updates."""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QScrollArea, QVBoxLayout, QWidget

from .. import __version__, autostart, fmt, i18n, paths, theme
from ..i18n import t
from .base import GlassPanel, Segmented, Toggle, button, label
from .state import LiveState


class SettingRow(QWidget):
    def __init__(self, title: str, text: str, control: QWidget, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 8)
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(label(title, 14, theme.TEXT, QFont.DemiBold))
        if text:
            column.addWidget(label(text, 12, theme.MUTED, wrap=True))
        layout.addLayout(column, 1)
        layout.addSpacing(20)
        layout.addWidget(control, 0, Qt.AlignVCenter)


class SettingsPage(QWidget):
    language_changed = Signal(str)
    check_updates = Signal()

    def __init__(self, live: LiveState, history, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.live = live
        self.history = history
        settings = live.settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        root.addWidget(label(t("settings.title"), 26, theme.TEXT, QFont.Bold))
        root.addWidget(label(t("settings.subtitle"), 13, theme.MUTED))

        self.panel = GlassPanel(radius=18)
        rows = QVBoxLayout(self.panel)
        rows.setContentsMargins(20, 8, 20, 8)
        rows.setSpacing(0)

        language = Segmented(list(i18n.LANGUAGES.items()), settings.language)
        language.changed.connect(self.language_changed.emit)
        rows.addWidget(SettingRow(t("settings.language"), t("settings.language_text"), language))

        interval = Segmented([(f"{v:g}", t("settings.seconds", n=f"{v:g}")) for v in (1.0, 2.0, 5.0)],
                             f"{settings.interval:g}")
        interval.changed.connect(lambda v: self._set("interval", float(v)))
        rows.addWidget(SettingRow(t("settings.interval"), t("settings.interval_text"), interval))

        cpu = Segmented([("core", t("settings.cpu.core")), ("total", t("settings.cpu.total"))], settings.cpu_mode)
        cpu.changed.connect(lambda v: self._set("cpu_mode", v))
        rows.addWidget(SettingRow(t("settings.cpu"), t("settings.cpu_text", cores=live.cores), cpu))

        retention = Segmented([(str(d), t("settings.days", n=d)) for d in (1, 7, 30)], str(settings.retention_days))
        retention.changed.connect(lambda v: self._set("retention_days", int(v)))
        rows.addWidget(SettingRow(t("settings.retention"), t("settings.retention_text"), retention))

        clear = button(t("settings.clear"), self.clear_history, primary=False, height=32, color=theme.ERROR_TEXT)
        self.size_row = SettingRow(t("settings.history"), "", clear)
        rows.addWidget(self.size_row)
        self.size_text = label("", 12, theme.MUTED, wrap=True)
        self.size_row.layout().itemAt(0).layout().addWidget(self.size_text)

        rows.addWidget(self._toggle_row("notifications", t("settings.notifications"), t("settings.notifications_text")))
        rows.addWidget(self._toggle_row("spikes", t("settings.spikes"), t("settings.spikes_text")))
        tray = t("settings.keep_running_text_mac") if sys.platform == "darwin" else t("settings.keep_running_text_win")
        rows.addWidget(self._toggle_row("keep_running", t("settings.keep_running"), tray))
        login = Toggle(settings.launch_at_login)
        login.toggled.connect(self._login)
        login_text = t("settings.login_text") if getattr(sys, "frozen", False) else t("settings.login_dev")
        rows.addWidget(SettingRow(t("settings.login"), login_text, login))
        root.addWidget(self.panel)

        about = GlassPanel(radius=18)
        about_layout = QHBoxLayout(about)
        about_layout.setContentsMargins(20, 14, 20, 14)
        column = QVBoxLayout()
        column.addWidget(label(f"WhatsRunning {__version__}", 14, theme.TEXT, QFont.DemiBold))
        self.cost = label("", 12, theme.MUTED)
        column.addWidget(self.cost)
        self.update_status = label("", 12, theme.MUTED, wrap=True)
        column.addWidget(self.update_status)
        about_layout.addLayout(column, 1)
        about_layout.addWidget(button(t("settings.check_updates"), self.check_updates.emit, primary=False, height=32))
        root.addWidget(about)
        root.addStretch(1)

        live.updated.connect(self._update_cost)
        self._size_timer = QTimer(self)
        self._size_timer.timeout.connect(self._update_size)
        self._size_timer.start(30_000)
        self._update_size()

    def highlight(self) -> None:
        """Called for `--settings`: briefly outline the settings panel in red."""
        self.panel.set_glow(theme.RED)
        QTimer.singleShot(1600, lambda: self.panel.set_glow(None))

    def _toggle_row(self, name: str, title: str, text: str) -> SettingRow:
        toggle = Toggle(getattr(self.live.settings, name))
        toggle.toggled.connect(lambda on: self._set(name, on))
        return SettingRow(title, text, toggle)

    def _set(self, name: str, value) -> None:
        setattr(self.live.settings, name, value)
        self.live.settings.save()

    def _login(self, on: bool) -> None:
        self.live.settings.launch_at_login = on
        self.live.settings.save()
        autostart.set_enabled(on)

    def _update_cost(self) -> None:
        if not self.isVisible() or not self.live.snapshot:
            return
        self.cost.setText(t("settings.cost", ms=f"{self.live.snapshot.took * 1000:.0f}",
                            count=self.live.snapshot.sample.process_count))

    def _update_size(self) -> None:
        path = paths.history_path()
        size = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                size += path.with_name(path.name + suffix).stat().st_size
            except OSError:
                pass
        oldest = self.history.oldest()
        since = fmt.stamp(oldest)[:16] if oldest else "–"
        self.size_text.setText(t("settings.history_text", size=fmt.size(size), since=since, path=str(path)))

    def set_update_status(self, text: str) -> None:
        self.update_status.setText(text)

    def clear_history(self) -> None:
        answer = QMessageBox.question(self, t("settings.clear"), t("settings.clear_confirm"),
                                      QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer == QMessageBox.Yes:
            self.history.clear()
            self.live.events_changed.emit()
            self._update_size()

