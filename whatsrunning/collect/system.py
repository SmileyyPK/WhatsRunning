"""The whole computer in one sample: CPU, RAM, swap, GPU, disks and network.

    sampler = SystemSampler()
    sample = sampler.sample()      # rates (disk, network) are per second since the previous sample

Disk space is read every 30 s (it barely changes); everything else on every sample.
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

import psutil

from .gpu import GpuReading


@dataclass
class Disk:
    mount: str
    used: int
    total: int

    @property
    def percent(self) -> float:
        return self.used / self.total * 100 if self.total else 0.0


@dataclass
class Interface:
    name: str
    up: float     # bytes/s sent
    down: float   # bytes/s received


@dataclass
class SystemSample:
    ts: float
    cpu: float                       # % of the whole computer
    per_core: list[float]
    ram_used: int
    ram_total: int
    swap_used: int
    swap_total: int
    disk_read: float                 # bytes/s, all disks
    disk_write: float
    net_up: float                    # bytes/s, all interfaces except loopback
    net_down: float
    disks: list[Disk] = field(default_factory=list)
    interfaces: list[Interface] = field(default_factory=list)
    gpu: GpuReading = field(default_factory=GpuReading)
    process_count: int = 0
    uptime: float = 0.0

    @property
    def ram_percent(self) -> float:
        return self.ram_used / self.ram_total * 100 if self.ram_total else 0.0

    @property
    def gpu_util(self) -> Optional[float]:
        main = self.gpu.main
        return main.util if main else None

    @property
    def vram_used(self) -> Optional[int]:
        main = self.gpu.main
        return main.mem_used if main else None

    @property
    def vram_total(self) -> Optional[int]:
        main = self.gpu.main
        return main.mem_total if main else None

    @property
    def vram_percent(self) -> Optional[float]:
        used, total = self.vram_used, self.vram_total
        return used / total * 100 if used is not None and total else None

    @property
    def fullest_disk(self) -> Optional[Disk]:
        return max(self.disks, key=lambda d: d.percent) if self.disks else None


def visible_disk(mount: str, fstype: str, opts: str, system: str = sys.platform) -> bool:
    """Disks a person cares about: the system disk and external or extra drives, not system snapshots."""
    if system == "darwin":
        read_only = "ro" in opts.replace(" ", "").split(",")
        return mount == "/" or (mount.startswith("/Volumes/") and fstype not in ("autofs", "devfs")
                                and not read_only)  # mounted installers (.dmg) are read-only
    if system.startswith("win"):
        return "cdrom" not in opts and bool(fstype)
    return mount == "/" or mount.startswith(("/home", "/mnt", "/media"))


def is_loopback(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith("lo") and (lowered[2:].isdigit() or lowered == "lo") or "loopback" in lowered


class SystemSampler:
    DISK_SPACE_EVERY = 30.0

    def __init__(self, gpu=None) -> None:
        from . import gpu as gpu_module
        self._gpu = gpu if gpu is not None else gpu_module.create()
        self._last_at = time.monotonic()
        self._last_disk = _disk_io()
        self._last_net = _net_io()
        self._disks: list[Disk] = []
        self._disks_at = 0.0
        psutil.cpu_percent(percpu=True)  # first call primes the counters
        self._boot = psutil.boot_time()

    @property
    def gpu_available(self) -> bool:
        return bool(getattr(self._gpu, "available", False))

    def sample(self, process_count: int = 0) -> SystemSample:
        now = time.monotonic()
        elapsed = max(1e-3, now - self._last_at)
        per_core = psutil.cpu_percent(percpu=True)
        cpu = sum(per_core) / len(per_core) if per_core else 0.0
        memory = psutil.virtual_memory()
        try:
            swap = psutil.swap_memory()
            swap_used, swap_total = int(swap.used), int(swap.total)
        except (OSError, RuntimeError):
            swap_used = swap_total = 0

        disk = _disk_io()
        read = max(0, disk[0] - self._last_disk[0]) / elapsed
        write = max(0, disk[1] - self._last_disk[1]) / elapsed
        net = _net_io()
        interfaces = []
        up = down = 0.0
        for name, (sent, received) in net.items():
            before = self._last_net.get(name)
            if before is None or is_loopback(name):
                continue
            if_up = max(0, sent - before[0]) / elapsed
            if_down = max(0, received - before[1]) / elapsed
            up += if_up
            down += if_down
            if if_up or if_down or sent or received:
                interfaces.append(Interface(name, if_up, if_down))
        self._last_disk, self._last_net, self._last_at = disk, net, now

        if now - self._disks_at > self.DISK_SPACE_EVERY or not self._disks:
            self._disks = _disk_space()
            self._disks_at = now
        try:
            gpu = self._gpu.sample()
        except Exception:
            gpu = GpuReading()
        interfaces.sort(key=lambda i: i.up + i.down, reverse=True)
        return SystemSample(
            ts=time.time(), cpu=cpu, per_core=list(per_core),
            ram_used=int(memory.total - memory.available), ram_total=int(memory.total),
            swap_used=swap_used, swap_total=swap_total, disk_read=read, disk_write=write,
            net_up=up, net_down=down, disks=list(self._disks), interfaces=interfaces, gpu=gpu,
            process_count=process_count, uptime=time.time() - self._boot)


def _disk_io() -> tuple[int, int]:
    try:
        counters = psutil.disk_io_counters()
    except (OSError, RuntimeError):
        counters = None
    return (int(counters.read_bytes), int(counters.write_bytes)) if counters else (0, 0)


def _net_io() -> dict[str, tuple[int, int]]:
    try:
        counters = psutil.net_io_counters(pernic=True)
    except (OSError, RuntimeError):
        return {}
    return {name: (int(c.bytes_sent), int(c.bytes_recv)) for name, c in counters.items()}


def _disk_space() -> list[Disk]:
    disks = []
    seen = set()
    try:
        partitions = psutil.disk_partitions(all=False)
    except (OSError, RuntimeError):
        partitions = []
    for part in partitions:
        if not visible_disk(part.mountpoint, part.fstype, part.opts) or part.mountpoint in seen:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (OSError, PermissionError):
            continue
        if usage.total <= 0:
            continue
        seen.add(part.mountpoint)
        # total - free, like Finder: on APFS "/" is the small sealed system volume, but free space is shared
        # by the whole container, so this counts the user's data too.
        disks.append(Disk(part.mountpoint.rstrip(os.sep) or part.mountpoint,
                          int(usage.total - usage.free), int(usage.total)))
    return disks
