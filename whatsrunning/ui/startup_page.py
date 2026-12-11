"""Startup: programs that start together with the computer, which ones are switched on, and which are new."""

from __future__ import annotations

import sys
import time
from typing import Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QTableView, QVBoxLayout, QWidget

from .. import fmt, theme
from ..collect.startup import StartupItem
from ..i18n import t
from .base import GlassPanel, button, label
from .icons import icon
from .processes import reveal
from .state import LiveState

NEW_FOR = 7 * 86400   # an item stays marked "new" for a week


class StartupModel(QAbstractTableModel):
    COLUMNS = ("name", "when", "where", "status", "seen")

    def __init__(self) -> None:
        super().__init__()
        self.items: list[StartupItem] = []
        self.first_seen: dict[str, float] = {}
        self.baseline = 0.0

    def set_items(self, items: list[StartupItem], first_seen: dict[str, float], baseline: float) -> None:
        self.beginResetModel()
        self.items, self.first_seen, self.baseline = list(items), dict(first_seen), baseline
        self.endResetModel()

    def is_new(self, item: StartupItem, now: Optional[float] = None) -> bool:
        seen = self.first_seen.get(item.key)
        now = time.time() if now is None else now
        return seen is not None and seen > self.baseline + 1 and now - seen < NEW_FOR

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return t(f"startup.col.{self.COLUMNS[section]}")
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        column = self.COLUMNS[index.column()]
        if role == Qt.DisplayRole:
            if column == "name":
                return ("● " if self.is_new(item) else "") + item.name
            if column == "when":
                if not item.automatic:
                    return t("startup.when.demand")
                return t("startup.when.boot" if item.kind in ("launch_daemon", "service") else "startup.when.login")
            if column == "where":
                return t(f"startup.kind.{item.kind}") + " · " + t(f"startup.scope.{item.scope}")
            if column == "status":
                return t("startup.on") if item.enabled else t("startup.off")
            if column == "seen":
                seen = self.first_seen.get(item.key)
                if self.is_new(item):
                    return t("startup.new", when=fmt.stamp(seen))
                return fmt.stamp(seen)[:10] if seen else "–"
        if role == Qt.ForegroundRole:
            if column == "name" and self.is_new(item):
                return QColor(theme.GPU)
            if column == "status":
                return QColor(theme.SUCCESS if item.enabled else theme.DIM)
            if not item.enabled or not item.automatic:
                return QColor(theme.DIM)
            return QColor(theme.TEXT if column == "name" else theme.MUTED)
        if role == Qt.ToolTipRole:
            return item.command or item.path
        if role == Qt.FontRole and column == "name":
            return theme.sans(13, QFont.DemiBold)
        return None


class StartupPage(QWidget):
    rescan = Signal()

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.live = live
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        head = QHBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(label(t("startup.title"), 26, theme.TEXT, QFont.Bold))
        self.subtitle = label(t("startup.scanning"), 13, theme.MUTED)
        column.addWidget(self.subtitle)
        head.addLayout(column)
        head.addStretch(1)
        self.reveal_button = button(t("proc.reveal_mac" if sys.platform == "darwin" else "proc.reveal_win"),
                                    self.reveal_selected, primary=False, height=34)
        head.addWidget(self.reveal_button)
        refresh = button(t("startup.refresh"), self.rescan.emit, primary=False, height=34)
        refresh.setIcon(icon("refresh", theme.TEXT, 14))
        head.addWidget(refresh)
        root.addLayout(head)

        panel = GlassPanel(radius=18)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        self.model = StartupModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in ((1, 130), (2, 230), (3, 90), (4, 170)):
            self.table.setColumnWidth(column, width)
        self.table.doubleClicked.connect(lambda *_: self.reveal_selected())
        layout.addWidget(self.table)
        root.addWidget(panel, 1)
        note = t("startup.note_mac") if sys.platform == "darwin" else t("startup.note_win")
        root.addWidget(label(note, 12, theme.DIM, wrap=True))
        live.startup_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        state = self.live.startup
        if state is None:
            return
        self.model.set_items(state.items, state.first_seen, state.baseline)
        automatic = sum(1 for i in state.items if i.automatic and i.enabled)
        new = sum(1 for i in state.items if self.model.is_new(i))
        text = t("startup.subtitle", count=len(state.items), automatic=automatic)
        if new:
            text += " · " + t("startup.new_count", count=new)
        self.subtitle.setText(text)

    def reveal_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            item = self.model.items[rows[0].row()]
            if item.path:
                reveal(item.path)
