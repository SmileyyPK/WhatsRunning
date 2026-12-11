"""The collector: samples the computer on its own thread and hands finished snapshots to the window.

Every tick (1, 2 or 5 s, see Settings) it takes a system sample and a process sample, checks the alert rules
and the spike detector, and feeds the aggregator. Once a minute the finished history rows are written to the
database; every 10 minutes the startup items are scanned again; every hour old history is deleted.
The window never waits for any of this: it only receives Snapshot objects through a queued Qt signal.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import psutil
from PySide6.QtCore import QMetaObject, QObject, Qt, QThread, QTimer, Signal, Slot

from .collect.procs import ProcInfo, ProcessSampler
from .collect.startup import StartupItem, scan
from .collect.system import SystemSample, SystemSampler
from .engine.aggregate import Aggregator
from .engine.alerts import Alert, AlertEngine
from .engine.detect import Spike, SpikeDetector
from .engine.history import Event, History
from .settings import Settings

FLUSH_EVERY = 60.0
STARTUP_EVERY = 600.0
PRUNE_EVERY = 3600.0


@dataclass
class Snapshot:
    sample: SystemSample
    procs: list[ProcInfo]
    alerts: list[Alert] = field(default_factory=list)
    spikes: list[Spike] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    took: float = 0.0          # seconds the sampling took (shown in Settings)


@dataclass
class StartupState:
    items: list[StartupItem]
    first_seen: dict[str, float]     # key -> when WhatsRunning first saw it
    baseline: float                  # when the first scan happened (items seen then are not "new")
    new: list[StartupItem] = field(default_factory=list)   # appeared since the previous scan


def system_metrics(sample: SystemSample) -> dict[str, Optional[float]]:
    disk = sample.fullest_disk
    return {"sys_cpu": sample.cpu, "sys_ram": sample.ram_percent, "sys_gpu": sample.gpu_util,
            "sys_vram": sample.vram_percent, "sys_disk": disk.percent if disk else None}


def by_app(procs: list[ProcInfo]) -> list[tuple[str, float, int]]:
    totals: dict[str, list] = {}
    for proc in procs:
        entry = totals.setdefault(proc.app, [0.0, 0])
        entry[0] += proc.cpu
        entry[1] += proc.memory
    return [(app, cpu, memory) for app, (cpu, memory) in totals.items()]


def diff_startup(items: list[StartupItem], known: dict[str, float]) -> tuple[list[StartupItem], list[str]]:
    """(items not seen before, keys that disappeared). The very first scan reports nothing as new."""
    if not known:
        return [], []
    keys = {item.key for item in items}
    return [i for i in items if i.key not in known], [k for k in known if k not in keys]


class Collector(QObject):
    snapshot = Signal(object)      # Snapshot
    startup = Signal(object)       # StartupState

    def __init__(self, settings: Settings, history: History) -> None:
        super().__init__()
        self.settings = settings
        self.history = history
        self._pending_rules: Optional[list] = None
        self._scan_requested = True
        self._timer: Optional[QTimer] = None

    # --- called from the window (any thread): only set flags, the tick picks them up ---------------------------

    def update_rules(self, rules: list) -> None:
        self._pending_rules = list(rules)

    def request_startup_scan(self) -> None:
        self._scan_requested = True

    # --- collector thread --------------------------------------------------------------------------------------

    @Slot()
    def start(self) -> None:
        self.system = SystemSampler()
        self.processes = ProcessSampler()
        self.aggregator = Aggregator()
        self.alerts = AlertEngine(self.settings.rules)
        self.spikes = SpikeDetector()
        self._last_tick = time.time()
        self._last_flush = time.monotonic()
        self._last_startup = 0.0
        self._last_prune = 0.0
        self.processes.sample()  # first sample only primes the CPU counters
        self._timer = QTimer()
        self._timer.timeout.connect(self.tick)
        self._timer.start(int(self.settings.interval * 1000))
        QTimer.singleShot(400, self.tick)

    @Slot()
    def stop(self) -> None:
        if self._timer:
            self._timer.stop()
        try:
            self.aggregator.flush()
            self.history.add(*self.aggregator.take())
        except Exception:
            pass

    @Slot()
    def tick(self) -> None:
        began = time.perf_counter()
        now = time.time()
        elapsed = max(0.1, now - self._last_tick)
        self._last_tick = now
        if self._pending_rules is not None:
            self.alerts.set_rules(self._pending_rules)
            self._pending_rules = None
        wanted = int(self.settings.interval * 1000)
        if self._timer and self._timer.interval() != wanted:
            self._timer.setInterval(wanted)

        sample = self.system.sample()
        procs = self.processes.sample(sample.gpu)
        sample.process_count = len(procs)
        self.aggregator.add(now, sample, procs, elapsed)

        divisor = float(psutil.cpu_count() or 1) if self.settings.cpu_mode == "total" else 1.0
        alerts = self.alerts.update(now, system_metrics(sample), procs, cpu_divisor=divisor)
        spikes = self.spikes.update(now, by_app(procs)) if self.settings.spikes else []
        events = []
        for alert in alerts:
            events.append(self.history.add_event(
                "alert", alert.subject, alert.value, ts=alert.ts,
                detail={"metric": alert.rule.metric, "threshold": alert.rule.threshold,
                        "seconds": alert.rule.seconds, "unit": alert.rule.unit, "pid": alert.pid}))
        for spike in spikes:
            events.append(self.history.add_event("spike", spike.app, spike.value, ts=spike.ts,
                                                 detail={"kind": spike.kind, "before": spike.before}))

        monotonic = time.monotonic()
        if monotonic - self._last_flush >= FLUSH_EVERY:
            self._last_flush = monotonic
            self.history.add(*self.aggregator.take())
        if monotonic - self._last_prune >= PRUNE_EVERY:
            self._last_prune = monotonic
            self.history.prune(self.settings.retention_days)
        if self._scan_requested or monotonic - self._last_startup >= STARTUP_EVERY:
            self._scan_requested = False
            self._last_startup = monotonic
            events += self._scan_startup()

        self.snapshot.emit(Snapshot(sample, procs, alerts, spikes, events, time.perf_counter() - began))

    def _scan_startup(self) -> list[Event]:
        items = scan()
        known = self.history.known_startup()
        new, gone = diff_startup(items, known)
        events = []
        for item in new:
            events.append(self.history.add_event("startup_new", item.name, detail={
                "command": item.command, "kind": item.kind, "scope": item.scope}))
        for key in gone:
            events.append(self.history.add_event("startup_gone", key.rsplit(":", 1)[-1], detail={"key": key}))
        if gone:
            self.history.forget_startup(gone)
        self.history.remember_startup([(i.key, i.name) for i in items])
        known = self.history.known_startup()
        baseline = min(known.values()) if known else time.time()
        self.startup.emit(StartupState(items, known, baseline, new))
        return events


class Monitor(QObject):
    """Owns the collector thread. Create once, call start(), and stop() before quitting."""

    def __init__(self, settings: Settings, history: History) -> None:
        super().__init__()
        self.thread = QThread()
        self.thread.setObjectName("collector")
        self.collector = Collector(settings, history)
        self.collector.moveToThread(self.thread)
        self.thread.started.connect(self.collector.start)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        if self.thread.isRunning():
            # Blocking: the last minute of history is written before the thread ends.
            QMetaObject.invokeMethod(self.collector, "stop", Qt.BlockingQueuedConnection)
            self.thread.quit()
            self.thread.wait(5000)
