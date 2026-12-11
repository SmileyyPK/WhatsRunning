"""Timeline: what loaded the computer over the last hour, 6 hours, 24 hours or 7 days.

The chart shows CPU, memory and GPU of the whole computer with alerts and spikes as markers; hovering it lists
the apps that used the most at that moment. Below, one lane per heavy app shows when it was busy.
Export writes the chosen period as CSV or JSON.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QStandardPaths, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from .. import fmt, theme
from ..engine import export
from ..i18n import t
from .base import GlassPanel, Segmented, button, label
from .charts import Lane, Lanes, LineChart, Marker, Series
from .overview import event_color
from .state import LiveState

RANGES = {"1h": (3600, 60), "6h": (21600, 300), "24h": (86400, 600), "7d": (604800, 3600)}


class Stat(QWidget):
    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(label(title.upper(), 10, theme.DIM, QFont.DemiBold))
        self.value = label("–", 18, theme.TEXT, QFont.DemiBold, mono=True)
        layout.addWidget(self.value)
        self.note = label("", 11, theme.MUTED)
        layout.addWidget(self.note)


class TimelinePage(QWidget):
    exported = Signal(str)

    def __init__(self, live: LiveState, history, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.live = live
        self.history = history
        self.range = "24h"
        self._busiest: dict[int, list] = {}
        self._step = 600
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        head = QHBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(label(t("timeline.title"), 26, theme.TEXT, QFont.Bold))
        self.subtitle = label("", 13, theme.MUTED)
        column.addWidget(self.subtitle)
        head.addLayout(column)
        head.addStretch(1)
        self.picker = Segmented([(k, t(f"timeline.range.{k}")) for k in RANGES], self.range)
        self.picker.changed.connect(self.set_range)
        head.addWidget(self.picker)
        head.addSpacing(8)
        head.addWidget(button(t("timeline.export_csv"), lambda: self.export("csv"), primary=False, height=34))
        head.addWidget(button(t("timeline.export_json"), lambda: self.export("json"), primary=True, height=34))
        root.addLayout(head)

        stats_panel = GlassPanel(radius=18)
        stats = QHBoxLayout(stats_panel)
        stats.setContentsMargins(20, 12, 20, 12)
        self.stat_cpu = Stat(t("timeline.stat.cpu"))
        self.stat_peak = Stat(t("timeline.stat.peak"))
        self.stat_ram = Stat(t("timeline.stat.ram"))
        self.stat_gpu = Stat(t("timeline.stat.gpu"))
        self.stat_alerts = Stat(t("timeline.stat.alerts"))
        self.stat_top = Stat(t("timeline.stat.top"))
        for stat in (self.stat_cpu, self.stat_peak, self.stat_ram, self.stat_gpu, self.stat_alerts, self.stat_top):
            stats.addWidget(stat, 1)
        root.addWidget(stats_panel)

        chart_panel = GlassPanel(radius=18)
        chart_layout = QVBoxLayout(chart_panel)
        chart_layout.setContentsMargins(14, 12, 14, 10)
        legend = QHBoxLayout()
        legend.addWidget(label(t("timeline.chart").upper(), 11, theme.MUTED, QFont.DemiBold))
        legend.addStretch(1)
        for color, key in ((theme.CPU, "metric.cpu"), (theme.RAM, "metric.ram"), (theme.GPU, "metric.gpu")):
            legend.addWidget(label(f'<span style="color:{color}">━</span> {t(key)}', 11, theme.MUTED))
            legend.addSpacing(8)
        legend.addWidget(label(f'<span style="color:{theme.RED}">●</span> {t("timeline.alert")}  '
                               f'<span style="color:{theme.WARN}">●</span> {t("timeline.spike")}', 11, theme.MUTED))
        chart_layout.addLayout(legend)
        self.chart = LineChart(axis=True, height=220)
        self.chart.tooltip = self._tooltip
        chart_layout.addWidget(self.chart, 1)
        root.addWidget(chart_panel, 3)

        lanes_panel = GlassPanel(radius=18)
        lanes_layout = QVBoxLayout(lanes_panel)
        lanes_layout.setContentsMargins(14, 12, 14, 12)
        lanes_head = QHBoxLayout()
        lanes_head.addWidget(label(t("timeline.lanes").upper(), 11, theme.MUTED, QFont.DemiBold))
        lanes_head.addStretch(1)
        lanes_head.addWidget(label(t("timeline.lanes_hint"), 11, theme.DIM))
        lanes_layout.addLayout(lanes_head)
        self.lanes = Lanes()
        lanes_layout.addWidget(self.lanes)
        self.empty = label(t("timeline.empty"), 13, theme.DIM, wrap=True)
        lanes_layout.addWidget(self.empty)
        lanes_layout.addStretch(1)
        root.addWidget(lanes_panel, 2)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(60_000)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def set_range(self, key: str) -> None:
        self.range = key
        self.refresh()

    def period(self) -> tuple[float, float, int]:
        span, step = RANGES[self.range]
        end = time.time()
        return end - span, end, step

    def refresh(self) -> None:
        if not self.isVisible():
            return
        start, end, step = self.period()
        self._step = step
        self._busiest = {}
        points = self.history.system(start, end, step)
        times = [p.ts + step / 2 for p in points]
        events = self.history.events(start, end, kinds=("alert", "spike"), limit=400)
        markers = [Marker(e.ts, event_color(e.kind)) for e in events]
        self.chart.set_data([Series([p.ram for p in points], theme.RAM, width=1.6, label=t("metric.ram")),
                             Series([p.gpu for p in points], theme.GPU, width=1.6, label=t("metric.gpu")),
                             Series([p.cpu for p in points], theme.CPU, fill=True, label=t("metric.cpu"))],
                            times, 100, start, end, markers)

        top = self.history.top_apps(start, end, limit=8)
        series = self.history.app_series([a for a, _c, _m in top], start, end, step)
        buckets = [int(start // step * step) + i * step for i in range(int((end - start) // step) + 2)]
        buckets = [b for b in buckets if b < end]
        lanes = [Lane(app, theme.LANES[i % len(theme.LANES)],
                      [self.live.proc_cpu(series.get(app, {}).get(b, 0.0)) for b in buckets],
                      note=fmt.percent(self.live.proc_cpu(cpu), 1)) for i, (app, cpu, _m) in enumerate(top)]
        self.lanes.set_data(lanes, [b + step / 2 for b in buckets], start, end)
        self.lanes.setVisible(bool(lanes))
        self.empty.setVisible(not lanes)

        if points:
            cpu = sum(p.cpu for p in points) / len(points)
            peak = max(points, key=lambda p: p.cpu_max)
            ram = sum(p.ram for p in points) / len(points)
            gpus = [p.gpu for p in points if p.gpu is not None]
            self.stat_cpu.value.setText(fmt.percent(cpu))
            self.stat_peak.value.setText(fmt.percent(peak.cpu_max))
            self.stat_peak.note.setText(t("timeline.at", when=fmt.clock(peak.ts)))
            self.stat_ram.value.setText(fmt.percent(ram))
            self.stat_gpu.value.setText(fmt.percent(sum(gpus) / len(gpus)) if gpus else "–")
            covered = len(points) * step
            self.subtitle.setText(t("timeline.subtitle", covered=fmt.duration(min(covered, end - start)),
                                    since=fmt.stamp(points[0].ts)))
        else:
            for stat in (self.stat_cpu, self.stat_peak, self.stat_ram, self.stat_gpu):
                stat.value.setText("–")
                stat.note.setText("")
            self.subtitle.setText(t("timeline.subtitle_empty"))
        alerts = sum(1 for e in events if e.kind == "alert")
        spikes = sum(1 for e in events if e.kind == "spike")
        self.stat_alerts.value.setText(str(alerts))
        self.stat_alerts.note.setText(t("timeline.spikes", count=spikes))
        if top:
            self.stat_top.value.setText(top[0][0][:18])
            self.stat_top.note.setText(t("timeline.top_note", cpu=fmt.percent(self.live.proc_cpu(top[0][1]), 1)))
        else:
            self.stat_top.value.setText("–")
            self.stat_top.note.setText("")

    def _tooltip(self, ts: float, _index: int) -> list[tuple[str, str]]:
        bucket = int((ts - self._step / 2) // self._step * self._step)
        if bucket not in self._busiest:
            self._busiest[bucket] = self.history.busiest_at(bucket, bucket + self._step, 3)
        rows = []
        for app, cpu, memory in self._busiest[bucket]:
            rows.append((theme.DIM, f"{app}  {fmt.percent(self.live.proc_cpu(cpu), 1)} · {fmt.size(memory)}"))
        return rows

    def export(self, kind: str) -> None:
        start, end, _step = self.period()
        folder = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
        name = f"WhatsRunning-{time.strftime('%Y-%m-%d-%H%M')}-{self.range}.{kind}"
        path, _filter = QFileDialog.getSaveFileName(self, t("timeline.export_title"), str(Path(folder) / name),
                                                    "CSV (*.csv)" if kind == "csv" else "JSON (*.json)")
        if not path:
            return
        try:
            startup = self.live.startup.items if self.live.startup else []
            report = export.build(self.history, start, end, startup)
            files = (export.write_csv if kind == "csv" else export.write_json)(report, path)
        except OSError as error:
            QMessageBox.warning(self, t("timeline.export_title"), t("timeline.export_failed", error=str(error)))
            return
        self.exported.emit(t("timeline.exported", count=len(files), name=Path(files[0]).name))
