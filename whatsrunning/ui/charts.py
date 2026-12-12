"""Charts drawn with QPainter: live sparklines, the timeline chart with hover, app lanes and meters.

Nothing here knows about processes or history: widgets get plain lists of numbers and repaint only when
their data changes, so a dozen charts cost almost nothing per update.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import fmt, theme


@dataclass
class Series:
    values: Sequence[Optional[float]]
    color: str
    fill: bool = False
    width: float = 2.0
    label: str = ""
    dashed: bool = False


@dataclass
class Marker:
    ts: float
    color: str
    text: str = ""


def _path(points: list[Optional[QPointF]]) -> list[QPainterPath]:
    """Polylines through the points; None breaks the line (no data)."""
    paths, current = [], None
    for point in points:
        if point is None:
            if current is not None:
                paths.append(current)
            current = None
            continue
        if current is None:
            current = QPainterPath(point)
        else:
            current.lineTo(point)
    if current is not None:
        paths.append(current)
    return paths


def nice_max(value: float) -> float:
    """A round axis maximum at or above value: 0.7 -> 1, 37 -> 50, 1300 -> 2000."""
    if value <= 0:
        return 1.0
    magnitude = 10 ** len(str(int(value))) / 10 if value >= 1 else 1.0
    for step in (1, 2, 2.5, 5, 10):
        if value <= step * magnitude:
            return step * magnitude
    return 10 * magnitude



def _gap_limit(times: list[float]) -> Optional[float]:
    """A pause longer than this between two points is a hole in the history, not a slope (3× the usual step)."""
    steps = sorted(b - a for a, b in zip(times, times[1:]) if b > a)
    return steps[len(steps) // 2] * 3 if len(steps) >= 3 else None

class LineChart(QWidget):
    """Lines over time. With `axis` it draws time and value labels and shows a hover cross with values.

    set_data(series, times, y_max, start, end): times are the x positions (epoch seconds) of the values.
    hovered(ts) is emitted while the mouse moves over the plot (None when it leaves).
    """

    hovered = Signal(object)

    def __init__(self, axis: bool = False, height: int = 48, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.axis = axis
        self.series: list[Series] = []
        self.times: list[float] = []
        self.markers: list[Marker] = []
        self.y_max: Optional[float] = 100.0
        self.start = self.end = 0.0
        self.value_format: Callable[[float], str] = lambda v: f"{v:.0f}%"
        self.tooltip: Optional[Callable[[float, int], list[tuple[str, str]]]] = None
        self._hover_x: Optional[float] = None
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding if axis else QSizePolicy.Fixed)
        if not axis:
            self.setFixedHeight(height)
        self.setMouseTracking(axis)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    def sizeHint(self) -> QSize:
        return QSize(240, self.minimumHeight())

    def set_data(self, series: list[Series], times: Optional[list[float]] = None, y_max: Optional[float] = 100.0,
                 start: Optional[float] = None, end: Optional[float] = None,
                 markers: Optional[list[Marker]] = None) -> None:
        self.series = series
        count = max((len(s.values) for s in series), default=0)
        self.times = list(times) if times is not None else list(range(count))
        self.start = start if start is not None else (self.times[0] if self.times else 0.0)
        self.end = end if end is not None else (self.times[-1] if self.times else 1.0)
        self.y_max = y_max
        self.markers = markers or []
        self.update()

    def plot_rect(self) -> QRectF:
        rect = QRectF(self.rect())
        if self.axis:
            return rect.adjusted(44, 10, -10, -24)
        return rect.adjusted(1, 3, -1, -1)

    def _top(self) -> float:
        if self.y_max is not None:
            return self.y_max
        peak = max((v for s in self.series for v in s.values if v is not None), default=0.0)
        return nice_max(peak * 1.1)

    def _x(self, ts: float, plot: QRectF) -> float:
        span = max(1e-9, self.end - self.start)
        return plot.left() + (ts - self.start) / span * plot.width()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        plot = self.plot_rect()
        top = self._top()
        if self.axis:
            self._paint_axis(painter, plot, top)
        gap = _gap_limit(self.times)
        for series in self.series:
            points: list[Optional[QPointF]] = []
            previous: Optional[float] = None
            for ts, value in zip(self.times, series.values):
                if previous is not None and gap and ts - previous > gap:
                    points.append(None)   # WhatsRunning was not recording here: break the line
                previous = ts
                if value is None:
                    points.append(None)
                    continue
                y = plot.bottom() - max(0.0, min(1.0, value / top)) * plot.height()
                points.append(QPointF(self._x(ts, plot), y))
            for path in _path(points):
                if path.elementCount() == 1:   # a lone value (e.g. the first minute of history): a dot
                    point = path.elementAt(0)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(series.color))
                    painter.drawEllipse(QPointF(point.x, point.y), 3.5, 3.5)
                    continue
                if series.fill and path.elementCount() > 1:
                    area = QPainterPath(path)
                    last = path.elementAt(path.elementCount() - 1)
                    first = path.elementAt(0)
                    area.lineTo(last.x, plot.bottom())
                    area.lineTo(first.x, plot.bottom())
                    area.closeSubpath()
                    gradient = QLinearGradient(0, plot.top(), 0, plot.bottom())
                    gradient.setColorAt(0.0, theme.color(series.color, 90))
                    gradient.setColorAt(1.0, theme.color(series.color, 0))
                    painter.fillPath(area, gradient)
                pen = QPen(QColor(series.color), series.width)
                pen.setJoinStyle(Qt.RoundJoin)
                pen.setCapStyle(Qt.RoundCap)
                if series.dashed:
                    pen.setStyle(Qt.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)
        for marker in self.markers:
            if self.start <= marker.ts <= self.end:
                x = self._x(marker.ts, plot)
                painter.setPen(QPen(theme.color(marker.color, 120), 1, Qt.DashLine))
                painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(marker.color))
                painter.drawEllipse(QPointF(x, plot.top() + 3), 3.5, 3.5)
        if self.axis and self._hover_x is not None:
            self._paint_hover(painter, plot, top)

    def _paint_axis(self, painter: QPainter, plot: QRectF, top: float) -> None:
        painter.setFont(theme.mono(10))
        for fraction in (0.0, 0.5, 1.0):
            y = plot.bottom() - fraction * plot.height()
            painter.setPen(QPen(QColor(255, 255, 255, 14 if fraction else 26), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(theme.DIM))
            painter.drawText(QRectF(0, y - 8, plot.left() - 8, 16), Qt.AlignRight | Qt.AlignVCenter,
                             self.value_format(top * fraction))
        span = self.end - self.start
        if span <= 0:
            return
        step = next((s for s in (60, 300, 600, 1800, 3600, 7200, 10800, 21600, 43200, 86400)
                     if span / s <= 8), 86400)
        local_offset = -time.localtime(self.start).tm_gmtoff
        first = ((self.start - local_offset) // step + 1) * step + local_offset
        tick = first
        while tick < self.end:
            x = self._x(tick, plot)
            painter.setPen(QPen(QColor(255, 255, 255, 10), 1))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            painter.setPen(QColor(theme.DIM))
            text = time.strftime("%a %H:%M" if span > 86400 * 1.5 else "%H:%M", time.localtime(tick))
            painter.drawText(QRectF(x - 40, plot.bottom() + 4, 80, 16), Qt.AlignCenter, text)
            tick += step

    def _paint_hover(self, painter: QPainter, plot: QRectF, top: float) -> None:
        if not self.times:
            return
        x = max(plot.left(), min(plot.right(), self._hover_x))
        ts = self.start + (x - plot.left()) / max(1.0, plot.width()) * (self.end - self.start)
        index = min(range(len(self.times)), key=lambda i: abs(self.times[i] - ts))
        x = self._x(self.times[index], plot)
        painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
        painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        rows: list[tuple[str, str]] = [("", fmt.clock(self.times[index]))]
        for series in self.series:
            if index < len(series.values) and series.values[index] is not None:
                y = plot.bottom() - max(0.0, min(1.0, series.values[index] / top)) * plot.height()
                painter.setPen(QPen(QColor(theme.BG), 2))
                painter.setBrush(QColor(series.color))
                painter.drawEllipse(QPointF(x, y), 4, 4)
                rows.append((series.color, f"{series.label}  {self.value_format(series.values[index])}"))
        if self.tooltip:
            rows += self.tooltip(self.times[index], index)
        self._paint_box(painter, plot, x, rows)

    def _paint_box(self, painter: QPainter, plot: QRectF, x: float, rows: list[tuple[str, str]]) -> None:
        painter.setFont(theme.sans(12))
        metrics = painter.fontMetrics()
        width = max(metrics.horizontalAdvance(text) for _c, text in rows) + 34
        height = len(rows) * 19 + 12
        left = x + 12 if x + 12 + width < plot.right() else x - 12 - width
        box = QRectF(left, plot.top() + 4, width, height)
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.setBrush(theme.GLASS_STRONG)
        painter.drawRoundedRect(box, 10, 10)
        for i, (color, text) in enumerate(rows):
            y = box.top() + 6 + i * 19
            if color:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(QRectF(box.left() + 10, y + 6, 8, 8), 2, 2)
            painter.setPen(QColor(theme.TEXT if i else theme.MUTED))
            painter.setFont(theme.sans(12, QFont.DemiBold if not i else QFont.Normal))
            painter.drawText(QRectF(box.left() + (24 if color else 10), y, width, 19), Qt.AlignVCenter, text)

    def mouseMoveEvent(self, event) -> None:
        if not self.axis:
            return
        plot = self.plot_rect()
        x = event.position().x()
        self._hover_x = x if plot.left() - 4 <= x <= plot.right() + 4 else None
        if self._hover_x is not None and self.end > self.start:
            self.hovered.emit(self.start + (x - plot.left()) / max(1.0, plot.width()) * (self.end - self.start))
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover_x = None
        self.hovered.emit(None)
        self.update()


@dataclass
class Lane:
    label: str
    color: str
    values: list[float]                 # one per bucket
    note: str = ""                      # right-hand text, e.g. "avg 12%"


class Lanes(QWidget):
    """One row per app: a strip whose brightness shows how much CPU the app used at that time."""

    LABEL = 170
    ROW = 26

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.lanes: list[Lane] = []
        self.times: list[float] = []
        self.peak = 100.0
        self.start = self.end = 0.0
        self.value_format: Callable[[float], str] = lambda v: f"{v:.0f}%"
        self._hover: Optional[tuple[int, int]] = None
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, lanes: list[Lane], times: list[float], start: float, end: float) -> None:
        self.lanes, self.times, self.start, self.end = lanes, times, start, end
        self.peak = max([max(l.values, default=0.0) for l in lanes] + [1.0])
        self.setFixedHeight(max(1, len(lanes)) * self.ROW + 4)
        self.update()

    def _strip(self) -> QRectF:
        return QRectF(44, 0, self.width() - 54, self.height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        strip = self._strip()
        count = len(self.times)
        cell = strip.width() / max(1, count)
        for row, lane in enumerate(self.lanes):
            y = row * self.ROW + 2
            back = QRectF(strip.left(), y + 3, strip.width(), self.ROW - 8)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 8))
            painter.drawRoundedRect(back, 5, 5)
            for index, value in enumerate(lane.values):
                if value <= 0.05:
                    continue
                strength = min(1.0, (value / self.peak) ** 0.6)
                painter.setBrush(theme.color(lane.color, int(40 + 215 * strength)))
                painter.drawRect(QRectF(strip.left() + index * cell, y + 3, max(1.0, cell + 0.4), self.ROW - 8))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(theme.BG), 2))
            painter.drawRoundedRect(back.adjusted(-1, -1, 1, 1), 6, 6)
            # label drawn over the strip start, on a dark chip so it stays readable
            painter.setFont(theme.sans(12, QFont.DemiBold))
            text = painter.fontMetrics().elidedText(lane.label, Qt.ElideRight, self.LABEL)
            width = painter.fontMetrics().horizontalAdvance(text) + 26
            chip = QRectF(strip.left() + 4, y + 5, width, self.ROW - 12)
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.color(theme.BG, 200))
            painter.drawRoundedRect(chip, 4, 4)
            painter.setBrush(QColor(lane.color))
            painter.drawEllipse(QPointF(chip.left() + 9, chip.center().y()), 3.5, 3.5)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(chip.adjusted(18, 0, 0, 0), Qt.AlignVCenter, text)
        if self._hover:
            row, index = self._hover
            if row < len(self.lanes) and index < count:
                lane = self.lanes[row]
                x = strip.left() + (index + 0.5) * cell
                text = f"{lane.label} · {fmt.clock(self.times[index])} · {self.value_format(lane.values[index])}"
                painter.setFont(theme.sans(12))
                width = painter.fontMetrics().horizontalAdvance(text) + 20
                left = min(max(strip.left(), x - width / 2), strip.right() - width)
                y = row * self.ROW + 2
                box = QRectF(left, y - 26 if row else y + self.ROW, width, 22)
                painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
                painter.setBrush(theme.GLASS_STRONG)
                painter.drawRoundedRect(box, 7, 7)
                painter.setPen(QColor(theme.TEXT))
                painter.drawText(box, Qt.AlignCenter, text)

    def mouseMoveEvent(self, event) -> None:
        strip = self._strip()
        pos = event.position()
        if not self.times or not strip.contains(pos):
            self._hover = None
        else:
            index = int((pos.x() - strip.left()) / max(1e-6, strip.width()) * len(self.times))
            self._hover = (int(pos.y() // self.ROW), max(0, min(len(self.times) - 1, index)))
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover = None
        self.update()


class Meter(QWidget):
    """A thin horizontal bar: fraction 0-1 in a colour, turning amber and red near full when `warn` is set."""

    def __init__(self, color: str = theme.RED, height: int = 6, warn: bool = False,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.color = color
        self.warn = warn
        self.fraction = 0.0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_fraction(self, value: Optional[float]) -> None:
        value = 0.0 if value is None else max(0.0, min(1.0, value))
        if abs(value - self.fraction) > 0.001:
            self.fraction = value
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 18))
        painter.drawRoundedRect(rect, radius, radius)
        if self.fraction > 0:
            color = self.color
            if self.warn and self.fraction >= 0.9:
                color = theme.RED
            elif self.warn and self.fraction >= 0.75:
                color = theme.WARN
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(0, 0, max(rect.height(), rect.width() * self.fraction), rect.height()),
                                    radius, radius)


class CoreBars(QWidget):
    """Tiny vertical bars, one per CPU core."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.values: list[float] = []
        self.setFixedHeight(26)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_values(self, values: list[float]) -> None:
        self.values = values
        self.update()

    def paintEvent(self, event) -> None:
        if not self.values:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        count = len(self.values)
        gap = 2.0 if count < 32 else 1.0
        width = (self.width() - gap * (count - 1)) / count
        for i, value in enumerate(self.values):
            x = i * (width + gap)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 16))
            painter.drawRoundedRect(QRectF(x, 0, width, self.height()), 2, 2)
            height = self.height() * max(0.0, min(1.0, value / 100))
            if height > 0.5:
                painter.setBrush(theme.color(theme.CPU, int(120 + 135 * min(1.0, value / 100))))
                painter.drawRoundedRect(QRectF(x, self.height() - height, width, height), 2, 2)
