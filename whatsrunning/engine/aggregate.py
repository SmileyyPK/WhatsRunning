"""Turns samples taken every second or two into the rows kept in the history database.

    system rows: one per SYSTEM_STEP seconds (average and peak CPU, RAM, GPU, GPU memory, disk and network)
    app rows:    one per app per minute (average and peak CPU, memory, GPU, bytes read+written, process count)

Averages count the samples in which an app did not run as zero, so a minute's numbers mean "on average over
that minute". Only apps that did something worth remembering are kept (see keep_apps), which keeps a day of
history at a few megabytes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

SYSTEM_STEP = 10
APP_STEP = 60
MB = 1024 ** 2


@dataclass
class SystemRow:
    ts: int
    cpu: float
    cpu_max: float
    ram: float           # %
    gpu: Optional[float]
    vram: Optional[int]  # bytes
    disk_read: float     # bytes/s
    disk_write: float
    net_up: float
    net_down: float


@dataclass
class AppRow:
    ts: int
    app: str
    cpu: float           # average % of one core
    cpu_max: float
    memory: int          # average bytes
    gpu: float
    disk: int            # bytes read + written during the minute
    processes: int


@dataclass
class _SystemBucket:
    start: int
    n: int = 0
    cpu: float = 0.0
    cpu_max: float = 0.0
    ram: float = 0.0
    gpu: float = 0.0
    gpu_n: int = 0
    vram: float = 0.0
    vram_n: int = 0
    disk_read: float = 0.0
    disk_write: float = 0.0
    net_up: float = 0.0
    net_down: float = 0.0


@dataclass
class _AppBucket:
    cpu: float = 0.0
    cpu_max: float = 0.0
    memory: float = 0.0
    gpu: float = 0.0
    disk: float = 0.0
    processes: int = 0


@dataclass
class _AppMinute:
    start: int
    n: int = 0
    apps: dict[str, _AppBucket] = field(default_factory=dict)


def keep_apps(rows: list[AppRow], top: int = 10) -> list[AppRow]:
    """Apps worth storing: the top CPU and memory users plus anything that used CPU, GPU or the disk."""
    by_cpu = {r.app for r in sorted(rows, key=lambda r: r.cpu, reverse=True)[:top]}
    by_memory = {r.app for r in sorted(rows, key=lambda r: r.memory, reverse=True)[:top]}
    return [r for r in rows if r.app in by_cpu or r.app in by_memory or r.cpu >= 1.0 or r.gpu >= 1.0
            or r.memory >= 500 * MB or r.disk >= 50 * MB]


class Aggregator:
    def __init__(self) -> None:
        self._system: Optional[_SystemBucket] = None
        self._minute: Optional[_AppMinute] = None
        self.system_rows: list[SystemRow] = []
        self.app_rows: list[AppRow] = []

    def add(self, ts: float, sample, processes: Iterable, elapsed: float) -> None:
        """sample: SystemSample; processes: ProcInfo list; elapsed: seconds this sample stands for."""
        start = int(ts // SYSTEM_STEP * SYSTEM_STEP)
        if self._system and self._system.start != start:
            self._flush_system()
        bucket = self._system = self._system or _SystemBucket(start)
        bucket.n += 1
        bucket.cpu += sample.cpu
        bucket.cpu_max = max(bucket.cpu_max, sample.cpu)
        bucket.ram += sample.ram_percent
        if sample.gpu_util is not None:
            bucket.gpu += sample.gpu_util
            bucket.gpu_n += 1
        if sample.vram_used is not None:
            bucket.vram += sample.vram_used
            bucket.vram_n += 1
        bucket.disk_read += sample.disk_read
        bucket.disk_write += sample.disk_write
        bucket.net_up += sample.net_up
        bucket.net_down += sample.net_down

        minute_start = int(ts // APP_STEP * APP_STEP)
        if self._minute and self._minute.start != minute_start:
            self._flush_apps()
        minute = self._minute = self._minute or _AppMinute(minute_start)
        minute.n += 1
        now_apps: dict[str, _AppBucket] = {}
        for proc in processes:
            app = now_apps.setdefault(proc.app, _AppBucket())
            app.cpu += proc.cpu
            app.memory += proc.memory
            app.gpu += proc.gpu or 0.0
            app.disk += ((proc.read_rate or 0.0) + (proc.write_rate or 0.0)) * elapsed
            app.processes += 1
        for name, now in now_apps.items():
            total = minute.apps.setdefault(name, _AppBucket())
            total.cpu += now.cpu
            total.cpu_max = max(total.cpu_max, now.cpu)
            total.memory += now.memory
            total.gpu += now.gpu
            total.disk += now.disk
            total.processes = max(total.processes, now.processes)

    def flush(self) -> None:
        """Close the open buckets (when the app quits)."""
        if self._system:
            self._flush_system()
        if self._minute:
            self._flush_apps()

    def take(self) -> tuple[list[SystemRow], list[AppRow]]:
        """Finished rows since the last take()."""
        system, apps = self.system_rows, self.app_rows
        self.system_rows, self.app_rows = [], []
        return system, apps

    def _flush_system(self) -> None:
        b = self._system
        self._system = None
        if not b or not b.n:
            return
        self.system_rows.append(SystemRow(
            ts=b.start, cpu=b.cpu / b.n, cpu_max=b.cpu_max, ram=b.ram / b.n,
            gpu=b.gpu / b.gpu_n if b.gpu_n else None, vram=int(b.vram / b.vram_n) if b.vram_n else None,
            disk_read=b.disk_read / b.n, disk_write=b.disk_write / b.n, net_up=b.net_up / b.n,
            net_down=b.net_down / b.n))

    def _flush_apps(self) -> None:
        m = self._minute
        self._minute = None
        if not m or not m.n:
            return
        rows = [AppRow(ts=m.start, app=name, cpu=a.cpu / m.n, cpu_max=a.cpu_max, memory=int(a.memory / m.n),
                       gpu=a.gpu / m.n, disk=int(a.disk), processes=a.processes) for name, a in m.apps.items()]
        self.app_rows.extend(keep_apps(rows))
