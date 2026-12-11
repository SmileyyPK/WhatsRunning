"""GPU load and GPU memory, for the whole computer and per process.

macOS (IOKit):  every IOAccelerator entry has "PerformanceStatistics" ("Device Utilization %", memory in use).
                Its user clients carry the creating process ("pid 123, Name") and accumulated GPU time in ns,
                so per-process GPU load is the growth of that time divided by the wall time.
                Apple Silicon shares memory between CPU and GPU: there is no separate VRAM total.
Windows (PDH):  the counters Task Manager uses: "GPU Engine(*)\\Utilization Percentage",
                "GPU Adapter Memory(*)\\Dedicated Usage" and "GPU Process Memory(*)\\Dedicated Usage".
                Instance names carry the process id ("pid_1234_luid_..._engtype_3D").
Anything else (or any failure) gives no GPU at all instead of an error.
"""

from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class GpuAdapter:
    name: str
    util: Optional[float] = None       # % of the busiest engine, 0-100
    mem_used: Optional[int] = None     # bytes (dedicated VRAM, or GPU memory in use on shared-memory Macs)
    mem_total: Optional[int] = None    # bytes, None when the GPU shares the system memory
    shared: bool = False               # True on Apple Silicon (unified memory)


@dataclass
class GpuReading:
    adapters: list[GpuAdapter] = field(default_factory=list)
    per_pid: dict[int, float] = field(default_factory=dict)       # pid -> GPU %
    vram_per_pid: dict[int, int] = field(default_factory=dict)    # pid -> bytes (Windows only)

    @property
    def main(self) -> Optional[GpuAdapter]:
        """The adapter to show first: the busiest one, or the one with most memory in use."""
        if not self.adapters:
            return None
        return max(self.adapters, key=lambda a: ((a.util or 0), (a.mem_used or 0)))


class NullGpu:
    available = False

    def sample(self) -> GpuReading:
        return GpuReading()


# --- macOS -------------------------------------------------------------------------------------------------

_UTIL_KEYS = ("Device Utilization %", "GPU Activity(%)", "GPU Core Utilization")
_CREATOR = re.compile(r"pid\s+(\d+)")


def mac_adapters(entries: list[tuple[dict, list[dict]]]) -> list[GpuAdapter]:
    """IOAccelerator registry entries -> adapters (pure: tested with recorded entries)."""
    result = []
    for props, _children in entries:
        stats = props.get("PerformanceStatistics") or {}
        if not isinstance(stats, dict):
            continue
        util = next((stats[k] for k in _UTIL_KEYS if isinstance(stats.get(k), (int, float))), None)
        name = props.get("model")
        if isinstance(name, bytes):
            name = name.rstrip(b"\0").decode("utf-8", "replace")
        name = str(name or props.get("IOClass") or "GPU")
        if "vramUsedBytes" in stats:
            used = int(stats["vramUsedBytes"])
            free = stats.get("vramFreeBytes")
            total = used + int(free) if isinstance(free, int) else None
            result.append(GpuAdapter(name, util=_clamp(util), mem_used=used, mem_total=total))
        else:
            used = stats.get("In use system memory")
            result.append(GpuAdapter(name, util=_clamp(util), mem_used=int(used) if isinstance(used, int) else None,
                                     shared=True))
    return result


def mac_gpu_time(entries: list[tuple[dict, list[dict]]]) -> dict[int, int]:
    """pid -> accumulated GPU time in ns, summed over every GPU and command queue."""
    totals: dict[int, int] = {}
    for _props, children in entries:
        for child in children:
            match = _CREATOR.match(str(child.get("IOUserClientCreator") or ""))
            usage = child.get("AppUsage")
            if not match or not isinstance(usage, list):
                continue
            ns = sum(int(item.get("accumulatedGPUTime") or 0) for item in usage if isinstance(item, dict))
            if ns:
                pid = int(match.group(1))
                totals[pid] = totals.get(pid, 0) + ns
    return totals


class MacGpu:
    available = True

    def __init__(self) -> None:
        from . import cf
        self._cf = cf
        self._last_times: dict[int, int] = {}
        self._last_at = 0.0

    def sample(self) -> GpuReading:
        entries = self._cf.services("IOAccelerator")
        now = time.monotonic()
        times = mac_gpu_time(entries)
        per_pid: dict[int, float] = {}
        elapsed_ns = (now - self._last_at) * 1e9 if self._last_at else 0
        if elapsed_ns > 0:
            for pid, ns in times.items():
                delta = ns - self._last_times.get(pid, ns)
                if delta > 0:
                    per_pid[pid] = min(100.0, delta / elapsed_ns * 100)
        self._last_times, self._last_at = times, now
        return GpuReading(adapters=mac_adapters(entries), per_pid=per_pid)


# --- Windows -----------------------------------------------------------------------------------------------

_PID = re.compile(r"pid_(\d+)_")
_ENGINE = re.compile(r"luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)_phys_(\d+)_eng_(\d+)_engtype_(.*)$")
_LUID = re.compile(r"luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)")


def win_engine_load(values: dict[str, float]) -> tuple[dict[str, float], dict[int, float]]:
    """'GPU Engine' instances -> (adapter luid -> busiest engine %, pid -> GPU %), like Task Manager.

    An engine's load is the sum over the processes using it; a process's load is its busiest engine.
    """
    engines: dict[tuple[str, str, str], float] = {}
    per_pid: dict[int, dict[tuple, float]] = {}
    for name, value in values.items():
        pid_match, engine_match = _PID.search(name), _ENGINE.search(name)
        if not engine_match or value is None:
            continue
        key = engine_match.groups()[:3]
        engines[key] = engines.get(key, 0.0) + value
        if pid_match:
            pid_engines = per_pid.setdefault(int(pid_match.group(1)), {})
            pid_engines[key] = pid_engines.get(key, 0.0) + value
    adapters: dict[str, float] = {}
    for (luid, _phys, _eng), value in engines.items():
        adapters[luid] = max(adapters.get(luid, 0.0), min(100.0, value))
    return adapters, {pid: min(100.0, max(e.values())) for pid, e in per_pid.items() if e}


def win_memory(values: dict[str, float]) -> tuple[dict[str, int], dict[int, int]]:
    """'GPU Adapter Memory' or 'GPU Process Memory' instances -> (luid -> bytes, pid -> bytes)."""
    adapters: dict[str, int] = {}
    per_pid: dict[int, int] = {}
    for name, value in values.items():
        luid = _LUID.search(name)
        if not luid or value is None:
            continue
        adapters[luid.group(1)] = adapters.get(luid.group(1), 0) + int(value)
        pid = _PID.search(name)
        if pid:
            per_pid[int(pid.group(1))] = per_pid.get(int(pid.group(1)), 0) + int(value)
    return adapters, per_pid


def win_adapter_info() -> list[tuple[str, Optional[int]]]:
    """Display adapters from the registry: (name, dedicated memory in bytes)."""
    import winreg
    result = []
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base)
    except OSError:
        return result
    with root:
        for index in range(64):
            try:
                sub = winreg.EnumKey(root, index)
            except OSError:
                break
            if not sub.isdigit():
                continue
            try:
                with winreg.OpenKey(root, sub) as key:
                    name = str(winreg.QueryValueEx(key, "DriverDesc")[0])
                    memory = None
                    for value_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                        try:
                            raw = winreg.QueryValueEx(key, value_name)[0]
                        except OSError:
                            continue
                        memory = int.from_bytes(raw, "little") if isinstance(raw, bytes) else int(raw)
                        break
                    result.append((name, memory or None))
            except OSError:
                continue
    return result


class WinGpu:
    available = True
    COUNTERS = {
        "engine": r"\GPU Engine(*)\Utilization Percentage",
        "adapter_mem": r"\GPU Adapter Memory(*)\Dedicated Usage",
        "process_mem": r"\GPU Process Memory(*)\Dedicated Usage",
    }

    def __init__(self) -> None:
        from .pdh import Query
        self._query = Query(list(self.COUNTERS.values()))
        self._query.collect()  # rate counters need two collections
        self._info = win_adapter_info()

    def _name_for(self, index: int, used: int) -> tuple[str, Optional[int]]:
        # The registry does not carry the LUID: adapters with a lot of memory are the real GPUs,
        # so the busiest-memory LUID gets the adapter with the biggest dedicated memory.
        ranked = sorted(self._info, key=lambda item: item[1] or 0, reverse=True)
        return ranked[index] if index < len(ranked) else ("GPU", None)

    def sample(self) -> GpuReading:
        data = self._query.collect()
        engine_values = data.get(self.COUNTERS["engine"], {})
        adapter_load, per_pid = win_engine_load(engine_values)
        adapter_mem, _ = win_memory(data.get(self.COUNTERS["adapter_mem"], {}))
        _, vram_per_pid = win_memory(data.get(self.COUNTERS["process_mem"], {}))
        luids = sorted(set(adapter_load) | set(adapter_mem), key=lambda l: adapter_mem.get(l, 0), reverse=True)
        adapters = []
        for index, luid in enumerate(luids):
            if not adapter_mem.get(luid) and not adapter_load.get(luid):
                continue  # software adapters (Microsoft Basic Render) with nothing going on
            name, total = self._name_for(len(adapters), adapter_mem.get(luid, 0))
            adapters.append(GpuAdapter(name, util=adapter_load.get(luid, 0.0),
                                       mem_used=adapter_mem.get(luid), mem_total=total))
        return GpuReading(adapters=adapters, per_pid=per_pid, vram_per_pid=vram_per_pid)


def _clamp(value) -> Optional[float]:
    return None if value is None else max(0.0, min(100.0, float(value)))


def create():
    """The GPU reader for this system, or NullGpu when the system gives nothing."""
    try:
        if sys.platform == "darwin":
            return MacGpu()
        if sys.platform.startswith("win"):
            return WinGpu()
    except Exception:
        pass
    return NullGpu()
