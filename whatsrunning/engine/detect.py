"""Spotting apps that suddenly start using a lot more than usual.

For every app (all its processes together) the detector keeps a slow average of its CPU use (the baseline,
about 5 minutes) and a fast one (the last ~10 seconds). A CPU spike is when the fast average is well above
the baseline and above a floor that matters. A memory spike is when the app grows by at least 1 GB, and by
half of what it had, within a minute. A new app gets two minutes to settle before it can be reported, so
starting a program is not a "spike". Each app is reported at most once per COOLDOWN.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Iterable

GB = 1024 ** 3


@dataclass
class Spike:
    app: str
    kind: str          # "cpu" or "memory"
    value: float       # cpu: % of one core now; memory: bytes now
    before: float      # cpu: usual % of one core; memory: bytes a minute ago
    ts: float


@dataclass
class _AppState:
    first_seen: float
    last_seen: float
    baseline: float = 0.0
    fast: float = 0.0
    memory: deque = field(default_factory=lambda: deque(maxlen=600))   # (ts, bytes)


class SpikeDetector:
    BASELINE_SECONDS = 300.0
    FAST_SECONDS = 10.0
    WARMUP = 120.0
    COOLDOWN = 600.0
    CPU_FLOOR = 50.0          # % of one core
    CPU_FACTOR = 3.0
    CPU_MARGIN = 25.0
    MEMORY_WINDOW = 60.0
    MEMORY_MIN = 1 * GB
    MEMORY_FACTOR = 1.5

    def __init__(self) -> None:
        self._apps: dict[str, _AppState] = {}
        self._reported: dict[tuple[str, str], float] = {}
        self._last = 0.0

    def update(self, now: float, apps: Iterable[tuple[str, float, int]]) -> list[Spike]:
        """apps: (app name, CPU % of one core summed over its processes, memory bytes summed)."""
        dt = max(0.1, now - self._last) if self._last else 1.0
        self._last = now
        slow = min(1.0, dt / self.BASELINE_SECONDS)
        fast = min(1.0, dt / self.FAST_SECONDS)
        spikes: list[Spike] = []
        present = set()
        for app, cpu, memory in apps:
            present.add(app)
            state = self._apps.get(app)
            if state is None:
                state = self._apps[app] = _AppState(first_seen=now, last_seen=now, baseline=cpu, fast=cpu)
            state.last_seen = now
            state.fast += (cpu - state.fast) * fast
            settled = now - state.first_seen >= self.WARMUP
            if settled and state.fast >= max(self.CPU_FLOOR, state.baseline * self.CPU_FACTOR
                                             + self.CPU_MARGIN):
                if self._may_report(app, "cpu", now):
                    spikes.append(Spike(app, "cpu", state.fast, state.baseline, now))
            state.baseline += (cpu - state.baseline) * slow

            state.memory.append((now, memory))
            while state.memory and now - state.memory[0][0] > self.MEMORY_WINDOW:
                state.memory.popleft()
            oldest = state.memory[0][1] if state.memory else memory
            if (settled and memory - oldest >= self.MEMORY_MIN and memory >= oldest * self.MEMORY_FACTOR
                    and self._may_report(app, "memory", now)):
                spikes.append(Spike(app, "memory", float(memory), float(oldest), now))
        for app in [a for a, s in self._apps.items() if a not in present and now - s.last_seen > 60]:
            del self._apps[app]
        return spikes

    def _may_report(self, app: str, kind: str, now: float) -> bool:
        last = self._reported.get((app, kind))
        if last is not None and now - last < self.COOLDOWN:
            return False
        self._reported[(app, kind)] = now
        return True
