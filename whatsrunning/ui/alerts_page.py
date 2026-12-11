"""Alerts: the rules ("a process uses 90% CPU for 30 seconds") and the log of everything that happened
(alerts, sudden spikes, new or removed startup items)."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .. import fmt, theme
from ..engine.alerts import METRICS, AlertRule
from ..i18n import t
from .base import GlassPanel, Segmented, Toggle, button, label
from .icons import icon
from .overview import describe_event, event_color
from .state import LiveState

FILTERS = {"all": None, "alerts": ("alert",), "spikes": ("spike",), "startup": ("startup_new", "startup_gone")}


class RuleRow(QWidget):
    changed = Signal()
    removed = Signal()

    def __init__(self, rule: AlertRule, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.rule = rule
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(10)
        self.toggle = Toggle(rule.enabled)
        self.toggle.toggled.connect(self._edit)
        layout.addWidget(self.toggle)
        self.metric = QComboBox()
        for key in METRICS:
            self.metric.addItem(t(f"rule.metric.{key}"), key)
        self.metric.setCurrentIndex(list(METRICS).index(rule.metric))
        self.metric.setMinimumWidth(200)
        self.metric.currentIndexChanged.connect(self._metric_changed)
        layout.addWidget(self.metric)
        self.match = QLineEdit(rule.match)
        self.match.setObjectName("field")
        self.match.setPlaceholderText(t("rule.any_process"))
        self.match.setFixedWidth(150)
        self.match.textEdited.connect(self._edit)
        layout.addWidget(self.match)
        layout.addWidget(label("≥", 14, theme.MUTED))
        self.threshold = QDoubleSpinBox()
        self.threshold.setDecimals(1)
        self.threshold.setFixedWidth(78)
        self.threshold.valueChanged.connect(self._edit)
        layout.addWidget(self.threshold)
        self.unit = label("", 13, theme.MUTED)
        self.unit.setFixedWidth(26)
        layout.addWidget(self.unit)
        layout.addWidget(label(t("rule.for"), 13, theme.MUTED))
        self.seconds = QSpinBox()
        self.seconds.setRange(1, 3600)
        self.seconds.setValue(rule.seconds)
        self.seconds.setSuffix(" s")
        self.seconds.setFixedWidth(80)
        self.seconds.valueChanged.connect(self._edit)
        layout.addWidget(self.seconds)
        layout.addStretch(1)
        remove = QPushButton()
        remove.setIcon(icon("trash", theme.MUTED, 16))
        remove.setFixedSize(32, 32)
        remove.setCursor(Qt.PointingHandCursor)
        remove.setToolTip(t("rule.remove"))
        remove.setStyleSheet(theme.ghost_style(radius=8))
        remove.clicked.connect(self.removed.emit)
        layout.addWidget(remove)
        self._loading = True
        self._apply_metric(rule.metric)
        self.threshold.setValue(rule.threshold)
        self._loading = False

    def _apply_metric(self, metric: str) -> None:
        scope, unit = METRICS[metric]
        self.unit.setText(unit)
        self.match.setVisible(scope == "process")
        if unit == "GB":
            self.threshold.setRange(0.1, 1024)
            self.threshold.setSingleStep(0.5)
        else:
            self.threshold.setRange(1, 10000 if metric == "proc_cpu" else 100)
            self.threshold.setSingleStep(5)

    def _metric_changed(self) -> None:
        metric = self.metric.currentData()
        self._loading = True
        self._apply_metric(metric)
        self.threshold.setValue(4 if METRICS[metric][1] == "GB" else 90)
        self._loading = False
        self._edit()

    def _edit(self, *_args) -> None:
        if self._loading:
            return
        self.rule.enabled = self.toggle.isChecked()
        self.rule.metric = self.metric.currentData()
        self.rule.match = self.match.text().strip()
        self.rule.threshold = round(self.threshold.value(), 1)
        self.rule.seconds = self.seconds.value()
        self.changed.emit()


class AlertsPage(QWidget):
    def __init__(self, live: LiveState, history, on_rules: Callable[[], None],
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.live = live
        self.history = history
        self.on_rules = on_rules
        self.filter = "all"
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        root.addWidget(label(t("alerts.title"), 26, theme.TEXT, QFont.Bold))
        root.addWidget(label(t("alerts.subtitle"), 13, theme.MUTED, wrap=True))

        rules_panel = GlassPanel(radius=18)
        rules_layout = QVBoxLayout(rules_panel)
        rules_layout.setContentsMargins(18, 14, 18, 14)
        head = QHBoxLayout()
        head.addWidget(label(t("alerts.rules").upper(), 11, theme.MUTED, QFont.DemiBold))
        head.addStretch(1)
        add = button(t("alerts.add"), self.add_rule, primary=False, height=30)
        add.setIcon(icon("plus", theme.TEXT, 14))
        head.addWidget(add)
        rules_layout.addLayout(head)
        self.rules_box = QVBoxLayout()
        self.rules_box.setSpacing(0)
        rules_layout.addLayout(self.rules_box)
        self.no_rules = label(t("alerts.no_rules"), 12, theme.DIM)
        rules_layout.addWidget(self.no_rules)
        switches = QHBoxLayout()
        switches.setSpacing(10)
        self.notify = Toggle(live.settings.notifications)
        self.notify.toggled.connect(lambda on: self._setting("notifications", on))
        switches.addWidget(self.notify)
        switches.addWidget(label(t("alerts.notify"), 13, theme.TEXT))
        switches.addSpacing(24)
        self.spikes = Toggle(live.settings.spikes)
        self.spikes.toggled.connect(lambda on: self._setting("spikes", on))
        switches.addWidget(self.spikes)
        switches.addWidget(label(t("alerts.spikes"), 13, theme.TEXT))
        switches.addStretch(1)
        rules_layout.addSpacing(6)
        rules_layout.addLayout(switches)
        root.addWidget(rules_panel)

        log_panel = GlassPanel(radius=18)
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(18, 14, 18, 14)
        head = QHBoxLayout()
        head.addWidget(label(t("alerts.log").upper(), 11, theme.MUTED, QFont.DemiBold))
        head.addStretch(1)
        self.picker = Segmented([(k, t(f"alerts.filter.{k}")) for k in FILTERS], self.filter)
        self.picker.changed.connect(self.set_filter)
        head.addWidget(self.picker)
        clear = button(t("alerts.clear"), self.clear, primary=False, height=30)
        head.addWidget(clear)
        log_layout.addLayout(head)
        self.log = QListWidget()
        self.log.setSelectionMode(QListWidget.NoSelection)
        self.log.setFocusPolicy(Qt.NoFocus)
        self.log.setStyleSheet("QListWidget::item { padding: 6px 4px; border-bottom: 1px solid #1c1c1f; }")
        log_layout.addWidget(self.log, 1)
        root.addWidget(log_panel, 1)

        self._build_rules()
        live.events_changed.connect(self.refresh)

    def _setting(self, name: str, value: bool) -> None:
        setattr(self.live.settings, name, value)
        self.live.settings.save()

    def _build_rules(self) -> None:
        while self.rules_box.count():
            item = self.rules_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for rule in self.live.settings.rules:
            row = RuleRow(rule)
            row.changed.connect(self._rules_changed)
            row.removed.connect(lambda r=rule: self.remove_rule(r))
            self.rules_box.addWidget(row)
        self.no_rules.setVisible(not self.live.settings.rules)

    def _rules_changed(self) -> None:
        self.live.settings.save()
        self.on_rules()

    def add_rule(self) -> None:
        self.live.settings.rules.append(AlertRule("proc_cpu", 90, 30))
        self._build_rules()
        self._rules_changed()

    def remove_rule(self, rule: AlertRule) -> None:
        self.live.settings.rules = [r for r in self.live.settings.rules if r is not rule]
        self._build_rules()
        self._rules_changed()

    def set_filter(self, key: str) -> None:
        self.filter = key
        self.refresh()

    def clear(self) -> None:
        self.history.clear_events()
        self.refresh()
        self.live.events_changed.emit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        if not self.isVisible():
            return
        events = self.history.events(limit=300, kinds=FILTERS[self.filter])
        self.log.clear()
        for event in events:
            item = QListWidgetItem(f"{fmt.stamp(event.ts)}    "
                                   f"{describe_event(event, html=False, divisor=self.live.cpu_divisor)}")
            item.setForeground(theme.color(theme.TEXT))
            item.setIcon(_dot(event_color(event.kind)))
            self.log.addItem(item)
        if not events:
            item = QListWidgetItem(t("alerts.empty"))
            item.setForeground(theme.color(theme.DIM))
            self.log.addItem(item)


def _dot(color: str):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(7, 7, 10, 10))
    painter.end()
    return QIcon(pixmap)
