"""Every process in one sample: CPU, memory, threads, disk activity, GPU and VRAM.

CPU is counted like Activity Monitor: 100% = one full core (a process can use more than 100%).
The window converts it to Task Manager's "share of the whole computer" when that is chosen in Settings.

What psutil cannot read is filled in where the system allows it without administrator rights:
  macOS:    processes of other users (root daemons) are denied to psutil, but /bin/ps is set-uid and
            reports their CPU time and memory; disk activity comes from libproc's proc_pid_rusage
            (own processes only).
  Windows:  psutil reads every process; disk activity is io_counters().
Fields that stay unknown are None and are shown as "–".
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath
from typing import Optional

import psutil

from .gpu import GpuReading

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")


@dataclass
class ProcInfo:
    pid: int
    name: str
    app: str                         # grouping name: the .app bundle on macOS, the program name elsewhere
    user: str
    cpu: float                       # % of one core
    memory: int                      # resident memory in bytes
    threads: Optional[int]
    read_rate: Optional[float]       # bytes/s, None = the system does not tell
    write_rate: Optional[float]
    gpu: Optional[float]             # %
    vram: Optional[int]              # bytes (Windows only)
    started: float                   # create time (epoch)
    exe: str
    limited: bool = False            # True = only basic numbers (another user's process on macOS)


def app_name(name: str, exe: str, system: str = sys.platform) -> str:
    """Name processes are grouped under in history and the timeline.

    macOS: the outermost .app bundle in the path ('Google Chrome Helper (Renderer)' -> 'Google Chrome').
    Windows: the program name without '.exe'.
    """
    if system == "darwin" and exe:
        for part in PurePosixPath(exe).parts:
            if part.endswith(".app") and len(part) > 4:
                return part[:-4]
    if system.startswith("win"):
        base = PureWindowsPath(exe).name if exe else name
        base = base or name
        return base[:-4] if base.lower().endswith(".exe") else base
    return name


_PS_TIME = re.compile(r"^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$")


def parse_ps_time(text: str) -> Optional[float]:
    """CPU time from ps: '78:00.61', '1:02:03', '2-01:02:03' -> seconds."""
    match = _PS_TIME.match(text.strip())
    if not match:
        return None
    days, hours, minutes, seconds = match.groups()
    return (int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds))


def parse_ps(output: str) -> dict[int, tuple[float, int]]:
    """`ps -A -o pid=,time=,rss=` -> {pid: (cpu seconds, rss bytes)}."""
    result = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        cpu = parse_ps_time(parts[1])
        if cpu is None or not parts[2].isdigit():
            continue
        result[int(parts[0])] = (cpu, int(parts[2]) * 1024)
    return result


def _ps_snapshot() -> dict[int, tuple[float, int]]:
    try:
        out = subprocess.run(["/bin/ps", "-A", "-o", "pid=,time=,rss="], capture_output=True, text=True,
                             timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return parse_ps(out)


class _MacRusage:
    """proc_pid_rusage(RUSAGE_INFO_V2): bytes read and written by a process (own processes only)."""

    def __init__(self) -> None:
        import ctypes
        self._ctypes = ctypes
        self._lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        names = ("user_time system_time pkg_idle_wkups interrupt_wkups pageins wired_size resident_size "
                 "phys_footprint proc_start_abstime proc_exit_abstime child_user_time child_system_time "
                 "child_pkg_idle_wkups child_interrupt_wkups child_pageins child_elapsed_abstime "
                 "diskio_bytesread diskio_byteswritten").split()

        class RusageV2(ctypes.Structure):
            _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in names]

        self._struct = RusageV2

    def disk(self, pid: int) -> Optional[tuple[int, int]]:
        info = self._struct()
        if self._lib.proc_pid_rusage(pid, 2, self._ctypes.byref(info)) != 0:
            return None
        return int(info.diskio_bytesread), int(info.diskio_byteswritten)


class ProcessSampler:
    ATTRS = ["pid", "name", "username", "cpu_times", "memory_info", "num_threads", "create_time"]

    def __init__(self) -> None:
        if IS_WIN:
            self.ATTRS = self.ATTRS + ["io_counters"]
        self._prev: dict[int, tuple[float, float, Optional[tuple[int, int]], float]] = {}
        self._static: dict[tuple[int, float], tuple[str, str]] = {}   # (pid, started) -> (exe, app)
        self._rusage = None
        if IS_MAC:
            try:
                self._rusage = _MacRusage()
            except OSError:
                self._rusage = None
        self._own_pid = os.getpid()

    def _exe(self, proc: psutil.Process, pid: int, started: float, name: str) -> tuple[str, str]:
        key = (pid, started)
        cached = self._static.get(key)
        if cached is None:
            try:
                exe = proc.exe() or ""
            except (psutil.Error, OSError):
                exe = ""
            cached = (exe, app_name(name, exe))
            self._static[key] = cached
        return cached

    def sample(self, gpu: Optional[GpuReading] = None) -> list[ProcInfo]:
        gpu = gpu or GpuReading()
        now = time.monotonic()
        result: list[ProcInfo] = []
        denied: list[tuple[psutil.Process, dict]] = []
        alive: set[int] = set()
        for proc in psutil.process_iter(self.ATTRS, ad_value=None):
            info = proc.info
            pid = info.get("pid")
            if pid is None:
                continue
            alive.add(pid)
            if info.get("cpu_times") is None or info.get("memory_info") is None:
                denied.append((proc, info))
                continue
            times = info["cpu_times"]
            cpu_total = float(times.user + times.system)
            io = None
            if IS_WIN and info.get("io_counters") is not None:
                io = (int(info["io_counters"].read_bytes), int(info["io_counters"].write_bytes))
            elif self._rusage is not None:
                io = self._rusage.disk(pid)
            result.append(self._build(proc, info, now, cpu_total, int(info["memory_info"].rss), io, gpu, False))

        if denied and IS_MAC:
            snapshot = _ps_snapshot()
            for proc, info in denied:
                values = snapshot.get(info["pid"])
                if values:
                    result.append(self._build(proc, info, now, values[0], values[1], None, gpu, True))
        elif denied:
            for proc, info in denied:
                memory = info.get("memory_info")
                result.append(self._build(proc, info, now, None, int(memory.rss) if memory else 0, None, gpu, True))

        for pid in list(self._prev):
            if pid not in alive:
                del self._prev[pid]
        if len(self._static) > 4 * max(1, len(alive)):
            self._static = {k: v for k, v in self._static.items() if k[0] in alive}
        return result

    def _build(self, proc, info, now, cpu_total, memory, io, gpu: GpuReading, limited: bool) -> ProcInfo:
        pid = info["pid"]
        started = float(info.get("create_time") or 0.0)
        name = info.get("name") or f"pid {pid}"
        cpu = 0.0
        read_rate = write_rate = None
        previous = self._prev.get(pid)
        if previous and previous[3] == started:
            elapsed = max(1e-3, now - previous[0])
            if cpu_total is not None and previous[1] is not None:
                cpu = max(0.0, (cpu_total - previous[1]) / elapsed * 100)
            if io is not None and previous[2] is not None:
                read_rate = max(0, io[0] - previous[2][0]) / elapsed
                write_rate = max(0, io[1] - previous[2][1]) / elapsed
        elif io is not None:
            read_rate = write_rate = 0.0
        self._prev[pid] = (now, cpu_total, io, started)
        exe, app = self._exe(proc, pid, started, name)
        return ProcInfo(
            pid=pid, name=name, app=app, user=(info.get("username") or ""), cpu=cpu, memory=memory,
            threads=info.get("num_threads"), read_rate=read_rate, write_rate=write_rate,
            gpu=gpu.per_pid.get(pid, 0.0 if gpu.adapters else None),
            vram=gpu.vram_per_pid.get(pid) if gpu.vram_per_pid else None,
            started=started, exe=exe, limited=limited)
