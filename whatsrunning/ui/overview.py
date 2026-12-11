"""Overview: six live cards (CPU, GPU, memory, GPU memory, disks, network), the busiest processes right now
and the latest events."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import fmt, theme
from ..i18n import t
from .base import GlassPanel, label
from .charts import CoreBars, LineChart, Meter, Series
from .state import LiveState

SPARK_POINTS = 60


class MetricCard(GlassPanel):
    def __init__(self, title: str, color: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, radius=18, glow=color, glow_at=(0.0, 0.0), glow_alpha=34)
        self.color = color
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(4)
        top = QHBoxLayout()
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background: {color}; border-radius: 4px;")
        top.addWidget(dot)
        top.addSpacing(4)
        self.title = label(title.upper(), 11, theme.MUTED, QFont.DemiBold)
        top.addWidget(self.title)
        top.addStretch(1)
        self.corner = label("", 11, theme.DIM, mono=True)
        top.addWidget(self.corner)
        layout.addLayout(top)
        self.value = label("–", 30, theme.TEXT, QFont.Bold, mono=True)
        layout.addWidget(self.value)
        self.sub = label("", 12, theme.MUTED)
        self.sub.setTextInteractionFlags(Qt.NoTextInteraction)
        layout.addWidget(self.sub)
        self.extra = QVBoxLayout()
        self.extra.setSpacing(4)
        layout.addLayout(self.extra)
        layout.addStretch(1)
        self.chart = LineChart(height=44)
        layout.addWidget(self.chart)
        self.setMinimumHeight(176)


class ProcessRow(QWidget):
    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(4)
        line = QHBoxLayout()
        self.name = label("", 13, theme.TEXT, QFont.DemiBold)
        self.cpu = label("", 12, theme.TEXT, mono=True)
        self.mem = label("", 12, theme.MUTED, mono=True)
        self.mem.setFixedWidth(78)
        self.mem.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        line.addWidget(self.name, 1)
        line.addWidget(self.cpu)
        line.addWidget(self.mem)
        layout.addLayout(line)
        self.bar = Meter(theme.CPU, 4)
        layout.addWidget(self.bar)
        self.key = None

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()


class OverviewPage(QWidget):
    open_process = Signal(object)      # (pid, started)
    open_events = Signal()

    def __init__(self, live: LiveState, history, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.live = live
        self.history = history
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        head = QHBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(label(t("overview.title"), 26, theme.TEXT, QFont.Bold))
        self.subtitle = label("", 13, theme.MUTED)
        column.addWidget(self.subtitle)
        head.addLayout(column)
        head.addStretch(1)
        root.addLayout(head)

        grid = QGridLayout()
        grid.setSpacing(14)
        self.cpu = MetricCard(t("metric.cpu"), theme.CPU)
        self.gpu = MetricCard(t("metric.gpu"), theme.GPU)
        self.ram = MetricCard(t("metric.ram"), theme.RAM)
        self.vram = MetricCard(t("metric.vram"), theme.VRAM)
        self.disk = MetricCard(t("metric.disk"), theme.DISK)
        self.net = MetricCard(t("metric.net"), theme.NET)
        self.cores = CoreBars()
        self.cpu.extra.addWidget(self.cores)
        self.ram_bar = Meter(theme.RAM, 5, warn=True)
        self.ram.extra.addWidget(self.ram_bar)
        self.vram_bar = Meter(theme.VRAM, 5, warn=True)
        self.vram.extra.addWidget(self.vram_bar)
        self.disk_bar = Meter(theme.DISK, 5, warn=True)
        self.disk.extra.addWidget(self.disk_bar)
        for index, card in enumerate((self.cpu, self.gpu, self.ram, self.vram, self.disk, self.net)):
            grid.addWidget(card, index // 3, index % 3)
        root.addLayout(grid, 3)

        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        top_panel = GlassPanel(radius=18)
        top_layout = QVBoxLayout(top_panel)
        top_layout.setContentsMargins(18, 14, 18, 14)
        heading = QHBoxLayout()
        heading.addWidget(label(t("overview.top").upper(), 11, theme.MUTED, QFont.DemiBold))
        heading.addStretch(1)
        heading.addWidget(label(t("overview.top_hint"), 11, theme.DIM))
        top_layout.addLayout(heading)
        self.rows = []
        for _ in range(5):
            row = ProcessRow()
            row.clicked.connect(lambda r=row: r.key and self.open_process.emit(r.key))
            top_layout.addWidget(row)
            self.rows.append(row)
        top_layout.addStretch(1)
        bottom.addWidget(top_panel, 3)

        events_panel = GlassPanel(radius=18)
        events_layout = QVBoxLayout(events_panel)
        events_layout.setContentsMargins(18, 14, 18, 14)
        heading = QHBoxLayout()
        heading.addWidget(label(t("overview.events").upper(), 11, theme.MUTED, QFont.DemiBold))
        heading.addStretch(1)
        more = label(f'<a href="#" style="color:{theme.RED}; text-decoration:none">{t("overview.all_events")}</a>',
                     11)
        more.linkActivated.connect(lambda *_: self.open_events.emit())
        heading.addWidget(more)
        events_layout.addLayout(heading)
        self.event_labels = []
        for _ in range(5):
            item = label("", 12, theme.TEXT, wrap=True)
            item.setTextFormat(Qt.RichText)
            events_layout.addWidget(item)
            self.event_labels.append(item)
        self.no_events = label(t("overview.no_events"), 12, theme.DIM, wrap=True)
        events_layout.addWidget(self.no_events)
        events_layout.addStretch(1)
        bottom.addWidget(events_panel, 2)
        root.addLayout(bottom, 2)

        live.updated.connect(self.refresh)
        live.events_changed.connect(self.refresh_events)
        self.refresh_events()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
        self.refresh_events()

    def refresh(self) -> None:
        if not self.isVisible() or not self.live.snapshot:
            return
        snap = self.live.snapshot
        s = snap.sample
        times = list(self.live.times)[-SPARK_POINTS:]

        def tail(key: str) -> list:
            return list(self.live.series[key])[-SPARK_POINTS:]

        self.subtitle.setText(t("overview.subtitle", uptime=fmt.duration(s.uptime), count=s.process_count,
                                interval=f"{self.live.settings.interval:g}"))
        self.cpu.value.setText(fmt.percent(s.cpu))
        self.cpu.corner.setText(t("overview.cores", count=len(s.per_core)))
        self.cpu.sub.setText(t("overview.cpu_sub", load=_load()))
        self.cores.set_values(s.per_core)
        self.cpu.chart.set_data([Series(tail("cpu"), theme.CPU, fill=True)], times, 100)

        main = s.gpu.main
        if main is None:
            self.gpu.value.setText("–")
            self.gpu.sub.setText(t("overview.no_gpu"))
            self.gpu.corner.setText("")
        else:
            self.gpu.value.setText(fmt.percent(main.util))
            self.gpu.sub.setText(main.name)
            self.gpu.corner.setText(t("overview.gpus", count=len(s.gpu.adapters)) if len(s.gpu.adapters) > 1 else "")
        self.gpu.chart.set_data([Series(tail("gpu"), theme.GPU, fill=True)], times, 100)

        self.ram.value.setText(fmt.percent(s.ram_percent))
        self.ram.sub.setText(t("overview.ram_sub", used=fmt.size(s.ram_used), total=fmt.size(s.ram_total, 0),
                               swap=fmt.size(s.swap_used)))
        self.ram_bar.set_fraction(s.ram_percent / 100)
        self.ram.chart.set_data([Series(tail("ram"), theme.RAM, fill=True)], times, 100)

        if s.vram_used is None:
            self.vram.value.setText("–")
            self.vram.sub.setText(t("overview.no_gpu"))
            self.vram_bar.set_fraction(0)
        elif s.vram_total:
            self.vram.value.setText(fmt.percent(s.vram_percent))
            self.vram.sub.setText(t("overview.vram_sub", used=fmt.size(s.vram_used), total=fmt.size(s.vram_total, 0)))
            self.vram_bar.set_fraction((s.vram_percent or 0) / 100)
        else:
            self.vram.value.setText(fmt.size(s.vram_used))
            self.vram.sub.setText(t("overview.vram_shared"))
            self.vram_bar.set_fraction(s.vram_used / s.ram_total if s.ram_total else 0)
        vram_values = tail("vram")
        self.vram.chart.set_data([Series(vram_values, theme.VRAM, fill=True)], times,
                                 float(s.vram_total) if s.vram_total else None)

        self.disk.value.setText(fmt.rate(s.disk_read + s.disk_write))
        fullest = s.fullest_disk
        self.disk.sub.setText(t("overview.disk_sub", read=fmt.rate(s.disk_read), write=fmt.rate(s.disk_write)))
        if fullest:
            self.disk.corner.setText(t("overview.disk_free", mount=fullest.mount,
                                       free=fmt.size(fullest.total - fullest.used, 0)))
            self.disk_bar.set_fraction(fullest.percent / 100)
        self.disk.chart.set_data([Series(tail("disk_read"), theme.DISK, fill=True),
                                  Series(tail("disk_write"), theme.WARN, width=1.5)], times, None)

        self.net.value.setText(fmt.rate(s.net_down))
        self.net.sub.setText(t("overview.net_sub", down=fmt.rate(s.net_down), up=fmt.rate(s.net_up)))
        self.net.corner.setText(s.interfaces[0].name if s.interfaces else "")
        self.net.chart.set_data([Series(tail("net_down"), theme.NET, fill=True),
                                 Series(tail("net_up"), theme.GPU, width=1.5)], times, None)

        busiest = sorted(snap.procs, key=lambda p: p.cpu, reverse=True)[:len(self.rows)]
        scale = max(100.0, max((p.cpu for p in busiest), default=0.0)) if self.live.cpu_divisor == 1 else 100.0
        for row, proc in zip(self.rows, busiest):
            row.key = (proc.pid, proc.started)
            row.name.setText(proc.name)
            value = self.live.proc_cpu(proc.cpu)
            row.cpu.setText(fmt.percent(value, 1))
            row.mem.setText(fmt.size(proc.memory))
            row.bar.set_fraction(value / scale)
            row.show()
        for row in self.rows[len(busiest):]:
            row.hide()

    def refresh_events(self) -> None:
        events = self.history.events(limit=len(self.event_labels))
        for item, event in zip(self.event_labels, events):
            item.setText(f'<span style="color:{theme.DIM}; font-family:\'{theme.FONT_MONO}\'">'
                         f'{fmt.clock(event.ts)}</span>&nbsp;&nbsp;'
                         f'<span style="color:{event_color(event.kind)}">●</span>&nbsp;'
                         f'{describe_event(event, divisor=self.live.cpu_divisor)}')
            item.show()
        for item in self.event_labels[len(events):]:
            item.hide()
        self.no_events.setVisible(not events)


def _load() -> str:
    try:
        import os
        one, five, _ = os.getloadavg()
        return f"{one:.2f} · {five:.2f}"
    except (OSError, AttributeError):
        return "–"


def event_color(kind: str) -> str:
    return {"alert": theme.RED, "spike": theme.WARN, "startup_new": theme.GPU, "startup_gone": theme.DIM}.get(
        kind, theme.MUTED)


def describe_event(event, html: bool = True, divisor: float = 1.0) -> str:
    """One readable line for an event, in the interface language. divisor converts spike CPU (% of one core)
    to the chosen CPU scale."""
    detail = event.detail
    subject = _escape(event.subject) if html else event.subject
    if html and subject:
        subject = f"<b>{subject}</b>"
    if event.kind == "alert":
        metric = detail.get("metric", "")
        unit = detail.get("unit", "%")
        value = f"{event.value:.1f} {unit}" if unit == "GB" else f"{event.value:.0f}%"
        limit = f"{detail.get('threshold', 0):g} {unit}" if unit == "GB" else f"{detail.get('threshold', 0):g}%"
        what = t(f"rule.metric.{metric}")
        if subject:
            return t("event.alert_proc", subject=subject, what=what, value=value, limit=limit,
                     seconds=detail.get("seconds", 0))
        return t("event.alert_sys", what=what, value=value, limit=limit, seconds=detail.get("seconds", 0))
    if event.kind == "spike":
        if detail.get("kind") == "memory":
            return t("event.spike_mem", subject=subject, before=fmt.size(detail.get("before", 0)),
                     value=fmt.size(event.value))
        return t("event.spike_cpu", subject=subject, before=f"{detail.get('before', 0) / divisor:.0f}%",
                 value=f"{event.value / divisor:.0f}%")
    if event.kind == "startup_new":
        return t("event.startup_new", subject=subject)
    if event.kind == "startup_gone":
        return t("event.startup_gone", subject=subject)
    return subject


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

