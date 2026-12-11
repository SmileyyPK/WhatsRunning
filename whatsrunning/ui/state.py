"""What the window keeps in memory between snapshots: the last minutes of every number and every process.

Lives on the UI thread and is filled from Collector.snapshot. Pages read it when they repaint, so a page that
is not visible costs nothing.
"""

from __future__ import annotations

from collections import deque
from typing import Optional

import psutil
from PySide6.QtCore import QObject, Signal

from ..collect.procs import ProcInfo
from ..monitor import Snapshot, StartupState
from ..settings import Settings

LIVE_POINTS = 300          # samples kept for live charts (10 min at 2 s)
PROC_POINTS = 150


class LiveState(QObject):
    updated = Signal()
    startup_changed = Signal()
    events_changed = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.cores = psutil.cpu_count() or 1
        self.snapshot: Optional[Snapshot] = None
        self.startup: Optional[StartupState] = None
        self.times: deque = deque(maxlen=LIVE_POINTS)
        self.series: dict[str, deque] = {k: deque(maxlen=LIVE_POINTS) for k in
                                         ("cpu", "ram", "gpu", "vram", "disk_read", "disk_write", "net_up",
                                          "net_down")}
        self.proc_history: dict[tuple[int, float], dict[str, deque]] = {}
        self.app_live: dict[str, dict[str, deque]] = {}

    # --- units ---------------------------------------------------------------------------------------------

    @property
    def cpu_divisor(self) -> float:
        """Process CPU is stored as % of one core; in "whole computer" mode it is divided by the core count."""
        return float(self.cores) if self.settings.cpu_mode == "total" else 1.0

    def proc_cpu(self, value: float) -> float:
        return value / self.cpu_divisor

    # --- feeding -------------------------------------------------------------------------------------------

    def add(self, snap: Snapshot) -> None:
        self.snapshot = snap
        s = snap.sample
        self.times.append(s.ts)
        self.series["cpu"].append(s.cpu)
        self.series["ram"].append(s.ram_percent)
        self.series["gpu"].append(s.gpu_util)
        self.series["vram"].append(s.vram_used)
        self.series["disk_read"].append(s.disk_read)
        self.series["disk_write"].append(s.disk_write)
        self.series["net_up"].append(s.net_up)
        self.series["net_down"].append(s.net_down)

        alive = set()
        apps: dict[str, list[float]] = {}
        for proc in snap.procs:
            key = (proc.pid, proc.started)
            alive.add(key)
            history = self.proc_history.get(key)
            if history is None:
                history = self.proc_history[key] = {"t": deque(maxlen=PROC_POINTS), "cpu": deque(maxlen=PROC_POINTS),
                                                     "mem": deque(maxlen=PROC_POINTS)}
            history["t"].append(s.ts)
            history["cpu"].append(proc.cpu)
            history["mem"].append(proc.memory)
            total = apps.setdefault(proc.app, [0.0, 0.0])
            total[0] += proc.cpu
            total[1] += proc.memory
        for key in [k for k in self.proc_history if k not in alive]:
            del self.proc_history[key]
        for app, (cpu, memory) in apps.items():
            history = self.app_live.get(app)
            if history is None:
                history = self.app_live[app] = {"t": deque(maxlen=PROC_POINTS), "cpu": deque(maxlen=PROC_POINTS),
                                                "mem": deque(maxlen=PROC_POINTS)}
            history["t"].append(s.ts)
            history["cpu"].append(cpu)
            history["mem"].append(memory)
        for app in [a for a in self.app_live if a not in apps]:
            del self.app_live[app]
        self.updated.emit()
        if snap.events:
            self.events_changed.emit()

    def set_startup(self, state: StartupState) -> None:
        self.startup = state
        self.startup_changed.emit()

    # --- reading -------------------------------------------------------------------------------------------

    def procs(self) -> list[ProcInfo]:
        return self.snapshot.procs if self.snapshot else []

    def find(self, pid: int, started: float) -> Optional[ProcInfo]:
        for proc in self.procs():
            if proc.pid == pid and proc.started == started:
                return proc
        return None
