"""Processes: every process (or every app, with its processes added up) in a sortable, searchable table, and a
details panel with live charts, the app's history from the database and actions (show the file, end it)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Optional

import psutil
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLineEdit, QMenu, QMessageBox,
                               QStyledItemDelegate, QTableView, QVBoxLayout, QWidget)

from .. import fmt, theme
from ..collect.procs import IS_MAC, IS_WIN, ProcInfo
from ..i18n import t
from .base import GlassPanel, Segmented, button, label
from .charts import LineChart, Series
from .state import LiveState

SORT_ROLE = Qt.UserRole + 1
FRACTION_ROLE = Qt.UserRole + 2


@dataclass
class Row:
    key: Any                  # (pid, started) for processes, app name for apps
    name: str
    cpu: float                # % of one core
    memory: int
    gpu: Optional[float]
    vram: Optional[int]
    disk: Optional[float]     # bytes/s read + write
    threads: Optional[int]
    pid: Optional[int]
    user: str
    count: int = 1
    limited: bool = False


def process_rows(procs: list[ProcInfo]) -> list[Row]:
    return [Row((p.pid, p.started), p.name, p.cpu, p.memory, p.gpu, p.vram,
                None if p.read_rate is None else p.read_rate + (p.write_rate or 0.0), p.threads, p.pid, p.user,
                1, p.limited) for p in procs]


def app_rows(procs: list[ProcInfo]) -> list[Row]:
    apps: dict[str, Row] = {}
    for p in procs:
        row = apps.get(p.app)
        disk = None if p.read_rate is None else p.read_rate + (p.write_rate or 0.0)
        if row is None:
            apps[p.app] = Row(p.app, p.app, p.cpu, p.memory, p.gpu, p.vram, disk, p.threads, None, p.user, 1,
                              p.limited)
            continue
        row.cpu += p.cpu
        row.memory += p.memory
        row.gpu = _add(row.gpu, p.gpu)
        row.vram = _add(row.vram, p.vram)
        row.disk = _add(row.disk, disk)
        row.threads = _add(row.threads, p.threads)
        row.count += 1
        if row.user != p.user:
            row.user = "…"
    return list(apps.values())


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return a + b


class ProcessModel(QAbstractTableModel):
    """Rows stay in place between updates (only added or removed), so selection and scroll survive."""

    def __init__(self, live: LiveState) -> None:
        super().__init__()
        self.live = live
        self.mode = "processes"
        self.rows: list[Row] = []
        self._index: dict[Any, int] = {}
        self.columns: list[str] = []
        self.set_columns()

    def set_columns(self) -> None:
        if self.mode == "apps":
            columns = ["name", "cpu", "memory", "gpu", "vram", "disk", "count", "user"]
        else:
            columns = ["name", "cpu", "memory", "gpu", "vram", "disk", "pid", "user"]
        if not IS_WIN:
            columns.remove("vram")  # macOS does not tell GPU memory per process
        self.beginResetModel()
        self.columns = columns
        self.rows, self._index = [], {}
        self.endResetModel()

    def set_mode(self, mode: str) -> None:
        if mode != self.mode:
            self.mode = mode
            self.set_columns()

    def update(self, procs: list[ProcInfo]) -> None:
        new = app_rows(procs) if self.mode == "apps" else process_rows(procs)
        new_keys = {row.key for row in new}
        for i in range(len(self.rows) - 1, -1, -1):
            if self.rows[i].key not in new_keys:
                self.beginRemoveRows(QModelIndex(), i, i)
                del self.rows[i]
                self.endRemoveRows()
        self._index = {row.key: i for i, row in enumerate(self.rows)}
        added = [row for row in new if row.key not in self._index]
        for row in new:
            index = self._index.get(row.key)
            if index is not None:
                self.rows[index] = row
        if added:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(added) - 1)
            for row in added:
                self._index[row.key] = len(self.rows)
                self.rows.append(row)
            self.endInsertRows()
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.columns) - 1))

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        column = self.columns[section]
        if role == Qt.DisplayRole:
            return t(f"col.{column}")
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignLeft | Qt.AlignVCenter) if column in ("name", "user") else \
                int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = self.columns[index.column()]
        if role == Qt.DisplayRole:
            return self._text(row, column)
        if role == SORT_ROLE:
            value = {"name": row.name.lower(), "cpu": row.cpu, "memory": row.memory, "gpu": row.gpu,
                     "vram": row.vram, "disk": row.disk, "threads": row.threads, "pid": row.pid,
                     "user": row.user.lower(), "count": row.count}[column]
            return -1 if value is None else value
        if role == FRACTION_ROLE:
            if column == "cpu":
                return min(1.0, self.live.proc_cpu(row.cpu) / 100)
            if column == "memory":
                total = self.live.snapshot.sample.ram_total if self.live.snapshot else 0
                return min(1.0, row.memory / total * 4) if total else 0.0   # x4: 25% of RAM fills the bar
            if column == "gpu":
                return min(1.0, (row.gpu or 0) / 100)
            return None
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignLeft | Qt.AlignVCenter) if column in ("name", "user") else \
                int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            if column == "name":
                return QColor(theme.TEXT)
            return QColor(theme.MUTED if column in ("pid", "user", "threads", "count") else theme.TEXT)
        if role == Qt.FontRole and column != "name":
            return theme.mono(12)
        if role == Qt.ToolTipRole and column == "name" and row.limited:
            return t("proc.limited")
        return None

    def _text(self, row: Row, column: str) -> str:
        if column == "name":
            return row.name
        if column == "cpu":
            return fmt.percent(self.live.proc_cpu(row.cpu), 1)
        if column == "memory":
            return fmt.size(row.memory)
        if column == "gpu":
            return "–" if row.gpu is None else fmt.percent(row.gpu, 1)
        if column == "vram":
            return "–" if row.vram is None else fmt.size(row.vram)
        if column == "disk":
            return "–" if row.disk is None else fmt.rate(row.disk)
        if column == "threads":
            return "–" if row.threads is None else str(row.threads)
        if column == "pid":
            return "" if row.pid is None else str(row.pid)
        if column == "count":
            return str(row.count)
        return row.user

    def key_at(self, row: int):
        return self.rows[row].key if 0 <= row < len(self.rows) else None

    def row_of(self, key) -> Optional[int]:
        return self._index.get(key)


class FilterProxy(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self.needle = ""
        self.setSortRole(SORT_ROLE)
        self.setDynamicSortFilter(True)

    def set_needle(self, text: str) -> None:
        self.needle = text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent) -> bool:
        if not self.needle:
            return True
        row = self.sourceModel().rows[source_row]
        return self.needle in row.name.lower() or (row.pid is not None and self.needle == str(row.pid))


class BarDelegate(QStyledItemDelegate):
    """Draws a soft bar behind CPU, memory and GPU numbers so heavy rows stand out at a glance."""

    COLORS = {"cpu": theme.CPU, "memory": theme.RAM, "gpu": theme.GPU}

    def __init__(self, model: ProcessModel, parent=None) -> None:
        super().__init__(parent)
        self.model = model

    def paint(self, painter: QPainter, option, index) -> None:
        source = index.model().mapToSource(index) if hasattr(index.model(), "mapToSource") else index
        column = self.model.columns[source.column()]
        fraction = source.data(FRACTION_ROLE)
        if fraction and column in self.COLORS:
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(option.rect).adjusted(4, 7, -4, -7)
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.color(self.COLORS[column], int(30 + 90 * fraction)))
            width = rect.width() * fraction
            painter.drawRoundedRect(QRectF(rect.right() - width, rect.top(), width, rect.height()), 4, 4)
            painter.restore()
        super().paint(painter, option, index)


class DetailPanel(GlassPanel):
    end_requested = Signal()
    reveal_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, radius=18)
        self.setFixedWidth(280)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        self.name = label("", 18, theme.TEXT, QFont.Bold, wrap=True)
        layout.addWidget(self.name)
        self.meta = label("", 12, theme.MUTED, wrap=True)
        self.meta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.meta)
        layout.addSpacing(6)
        self.cpu_title = label("", 11, theme.MUTED, QFont.DemiBold)
        layout.addWidget(self.cpu_title)
        self.cpu_chart = LineChart(height=70)
        layout.addWidget(self.cpu_chart)
        self.mem_title = label("", 11, theme.MUTED, QFont.DemiBold)
        layout.addWidget(self.mem_title)
        self.mem_chart = LineChart(height=56)
        layout.addWidget(self.mem_chart)
        layout.addSpacing(4)
        self.day_title = label(t("proc.day").upper(), 11, theme.MUTED, QFont.DemiBold)
        layout.addWidget(self.day_title)
        self.day_chart = LineChart(height=70)
        layout.addWidget(self.day_chart)
        self.day_note = label("", 11, theme.DIM, wrap=True)
        layout.addWidget(self.day_note)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.reveal = button(t("proc.reveal_mac" if IS_MAC else "proc.reveal_win"), self.reveal_requested.emit,
                             primary=False, height=34)
        self.end = button(t("proc.end"), self.end_requested.emit, primary=False, height=34, color=theme.ERROR_TEXT)
        buttons.addWidget(self.reveal)
        buttons.addWidget(self.end)
        layout.addLayout(buttons)
        self.empty = label(t("proc.pick"), 13, theme.DIM, wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty)
        self.show_empty(True)

    def show_empty(self, empty: bool) -> None:
        for widget in (self.name, self.meta, self.cpu_title, self.cpu_chart, self.mem_title, self.mem_chart,
                       self.day_title, self.day_chart, self.day_note, self.reveal, self.end):
            widget.setVisible(not empty)
        self.empty.setVisible(empty)


class ProcessesPage(QWidget):
    def __init__(self, live: LiveState, history, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.live = live
        self.history = history
        self.selected: Any = None
        self._day_cache: tuple[Any, float, list] = (None, 0.0, [])
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        head = QHBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(label(t("proc.title"), 26, theme.TEXT, QFont.Bold))
        self.subtitle = label("", 13, theme.MUTED)
        column.addWidget(self.subtitle)
        head.addLayout(column)
        head.addStretch(1)
        self.mode = Segmented([("processes", t("proc.mode.processes")), ("apps", t("proc.mode.apps"))], "processes")
        self.mode.changed.connect(self.set_mode)
        head.addWidget(self.mode)
        self.search = QLineEdit()
        self.search.setObjectName("field")
        self.search.setPlaceholderText(t("proc.search"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        head.addWidget(self.search)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        table_panel = GlassPanel(radius=18)
        table_layout = QVBoxLayout(table_panel)
        table_layout.setContentsMargins(8, 8, 8, 8)
        self.model = ProcessModel(live)
        self.proxy = FilterProxy()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegate(BarDelegate(self.model, self.table))
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self._setup_header()
        table_layout.addWidget(self.table)
        body.addWidget(table_panel, 1)
        self.detail = DetailPanel()
        self.detail.end_requested.connect(self.end_selected)
        self.detail.reveal_requested.connect(self.reveal_selected)
        body.addWidget(self.detail)
        root.addLayout(body, 1)

        self.search.textChanged.connect(self.proxy.set_needle)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        live.updated.connect(self.refresh)

    def _setup_header(self) -> None:
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(48)
        header.setSectionResizeMode(0, QHeaderView.Stretch)   # the name takes what the numbers leave
        # Widths from the widest value each column shows, in the table's number font, so nothing is cut off.
        metrics = QFontMetrics(theme.mono(12))
        widest = {"cpu": "1000.0%", "memory": "999.9 MB", "gpu": "100.0%", "vram": "999.9 MB",
                  "disk": "999.9 KB/s", "pid": "999999", "user": "smileyy", "count": "9999"}
        for i, column in enumerate(self.model.columns):
            if column in widest:
                self.table.setColumnWidth(i, metrics.horizontalAdvance(widest[column]) + 28)
        self.table.sortByColumn(self.model.columns.index("cpu"), Qt.DescendingOrder)

    def set_mode(self, mode: str) -> None:
        self.model.set_mode(mode)
        self._setup_header()
        self.selected = None
        self.detail.show_empty(True)
        self.refresh()

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def select_process(self, key) -> None:
        if self.model.mode != "processes":
            self.mode.set_value("processes", emit=True)
        self.search.clear()
        self.refresh(force=True)
        row = self.model.row_of(key)
        if row is None:
            return
        index = self.proxy.mapFromSource(self.model.index(row, 0))
        self.table.selectRow(index.row())
        self.table.scrollTo(index, QAbstractItemView.PositionAtCenter)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self, force: bool = False) -> None:
        if not (self.isVisible() or force) or not self.live.snapshot:
            return
        procs = self.live.procs()
        self.model.update(procs)
        limited = sum(1 for p in procs if p.limited)
        apps = len({p.app for p in procs})
        text = t("proc.subtitle", count=len(procs), apps=apps)
        if limited and IS_MAC:
            text += " · " + t("proc.limited_count", count=limited)
        self.subtitle.setText(text)
        self._update_detail()

    def _selection_changed(self, *_args) -> None:
        rows = self.table.selectionModel().selectedRows()
        self.selected = self.model.key_at(self.proxy.mapToSource(rows[0]).row()) if rows else None
        self._update_detail()

    def _update_detail(self) -> None:
        key = self.selected
        if key is None:
            self.detail.show_empty(True)
            return
        if self.model.mode == "apps":
            row = next((r for r in self.model.rows if r.key == key), None)
            history = self.live.app_live.get(key)
            app = key
            proc = None
        else:
            proc = self.live.find(*key)
            row = next((r for r in self.model.rows if r.key == key), None)
            history = self.live.proc_history.get(key)
            app = proc.app if proc else None
        if row is None:
            self.detail.show_empty(True)
            return
        self.detail.show_empty(False)
        self.detail.name.setText(row.name)
        if proc:
            started = fmt.stamp(proc.started) if proc.started else "–"
            threads = f" · {t('proc.threads', count=proc.threads)}" if proc.threads else ""
            meta = [f"PID {proc.pid} · {proc.user or '–'}{threads}", t("proc.started", when=started,
                                                                ago=fmt.duration(time.time() - proc.started))]
            if proc.app != proc.name:
                meta.append(t("proc.part_of", app=proc.app))
            if proc.exe:
                meta.append(proc.exe)
            if proc.limited:
                meta.append(t("proc.limited"))
        else:
            meta = [t("proc.app_meta", count=row.count)]
        self.detail.meta.setText("\n".join(meta))
        self.detail.end.setVisible(proc is not None)
        self.detail.reveal.setVisible(bool(proc and proc.exe))
        cpu_now = self.live.proc_cpu(row.cpu)
        self.detail.cpu_title.setText(f"{t('metric.cpu').upper()} · {fmt.percent(cpu_now, 1)}")
        self.detail.mem_title.setText(f"{t('metric.ram').upper()} · {fmt.size(row.memory)}")
        if history:
            times = list(history["t"])
            cpu = [self.live.proc_cpu(v) for v in history["cpu"]]
            self.detail.cpu_chart.set_data([Series(cpu, theme.CPU, fill=True)], times,
                                           None if max(cpu, default=0) > 100 else 100)
            self.detail.mem_chart.set_data([Series(list(history["mem"]), theme.RAM, fill=True)], times, None)
        self._update_day(app)

    def _update_day(self, app: Optional[str]) -> None:
        if not app:
            self.detail.day_chart.set_data([])
            self.detail.day_note.setText("")
            return
        cached_app, cached_at, points = self._day_cache
        now = time.time()
        if cached_app != app or now - cached_at > 60:
            points = self.history.app_history(app, now - 86400, now, 600)
            self._day_cache = (app, now, points)
        if not points:
            self.detail.day_chart.set_data([])
            self.detail.day_note.setText(t("proc.day_empty"))
            return
        cpu = [self.live.proc_cpu(p[1]) for p in points]
        # With less than a day recorded, the chart spans what there is (at least an hour), not a mostly empty day.
        oldest = self.history.oldest() or now - 86400
        start = min(now - 3600, max(now - 86400, oldest))
        self.detail.day_chart.set_data([Series(cpu, theme.CPU, fill=True)], [p[0] for p in points], None,
                                       start=start, end=now)
        peak = max(points, key=lambda p: p[1])
        self.detail.day_note.setText(t("proc.day_note", app=app, peak=fmt.percent(self.live.proc_cpu(peak[1])),
                                       when=fmt.clock(peak[0]), memory=fmt.size(max(p[2] for p in points))))

    # --- actions -------------------------------------------------------------------------------------------

    def _menu(self, pos) -> None:
        index = self.table.indexAt(pos)
        if not index.isValid() or self.model.mode != "processes":
            return
        self.table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction(t("proc.reveal_mac" if IS_MAC else "proc.reveal_win"), self.reveal_selected)
        menu.addAction(t("proc.copy_path"), self.copy_path)
        menu.addSeparator()
        menu.addAction(t("proc.end"), self.end_selected)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _selected_proc(self) -> Optional[ProcInfo]:
        if self.model.mode != "processes" or self.selected is None:
            return None
        return self.live.find(*self.selected)

    def copy_path(self) -> None:
        from PySide6.QtWidgets import QApplication
        proc = self._selected_proc()
        if proc and proc.exe:
            QApplication.clipboard().setText(proc.exe)

    def reveal_selected(self) -> None:
        proc = self._selected_proc()
        if proc and proc.exe:
            reveal(proc.exe)

    def end_selected(self) -> None:
        proc = self._selected_proc()
        if not proc:
            return
        answer = QMessageBox.question(self, t("proc.end_title"), t("proc.end_text", name=proc.name, pid=proc.pid),
                                      QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer != QMessageBox.Yes:
            return
        try:
            process = psutil.Process(proc.pid)
            if process.create_time() != proc.started:
                return
            process.terminate()
            QTimer.singleShot(3000, lambda: _kill_if_alive(process))
        except psutil.AccessDenied:
            QMessageBox.warning(self, t("proc.end_title"), t("proc.end_denied", name=proc.name))
        except psutil.Error:
            pass


def _kill_if_alive(process: psutil.Process) -> None:
    try:
        if process.is_running():
            process.kill()
    except psutil.Error:
        pass


def reveal(path: str) -> None:
    """Shows a file in Finder or Explorer."""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", "-R", path])
        elif sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    except OSError:
        pass
