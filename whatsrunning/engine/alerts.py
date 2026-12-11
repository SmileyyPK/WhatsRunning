"""Alert rules: "a process uses 90% CPU for 30 seconds", "RAM is 90% full for a minute" and so on.

A rule fires once when its value stays at or above the threshold for the whole duration. It can fire again
for the same process or the whole computer only after the value has dropped below the threshold and then
stayed above it for the full duration again, and never more often than COOLDOWN seconds.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional

GB = 1024 ** 3

# metric -> (scope, unit)
METRICS: dict[str, tuple[str, str]] = {
    "proc_cpu": ("process", "%"),
    "proc_mem": ("process", "GB"),
    "proc_gpu": ("process", "%"),
    "sys_cpu": ("system", "%"),
    "sys_ram": ("system", "%"),
    "sys_gpu": ("system", "%"),
    "sys_vram": ("system", "%"),
    "sys_disk": ("system", "%"),
}


@dataclass
class AlertRule:
    metric: str
    threshold: float
    seconds: int
    enabled: bool = True
    match: str = ""      # process rules only: part of the process or app name ("" = any process)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    @property
    def scope(self) -> str:
        return METRICS.get(self.metric, ("system", "%"))[0]

    @property
    def unit(self) -> str:
        return METRICS.get(self.metric, ("system", "%"))[1]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Optional["AlertRule"]:
        if not isinstance(data, dict) or data.get("metric") not in METRICS:
            return None
        try:
            return cls(metric=data["metric"], threshold=float(data.get("threshold", 90)),
                       seconds=max(1, int(data.get("seconds", 30))), enabled=bool(data.get("enabled", True)),
                       match=str(data.get("match") or ""), id=str(data.get("id") or uuid.uuid4().hex[:8]))
        except (TypeError, ValueError):
            return None


def default_rules() -> list[AlertRule]:
    return [
        AlertRule("proc_cpu", 90, 30, id="cpu90"),
        AlertRule("sys_ram", 90, 60, id="ram90"),
        AlertRule("proc_mem", 4, 60, enabled=False, id="mem4"),
        AlertRule("sys_disk", 95, 10, id="disk95"),
    ]


@dataclass
class Alert:
    rule: AlertRule
    value: float          # in the rule's unit
    ts: float
    subject: str = ""     # process name ("" for the whole computer)
    pid: Optional[int] = None


class AlertEngine:
    COOLDOWN = 300.0

    def __init__(self, rules: Iterable[AlertRule] = ()) -> None:
        self.rules: list[AlertRule] = list(rules)
        self._since: dict[tuple, float] = {}     # (rule id, subject key) -> when the value went over
        self._fired: dict[tuple, float] = {}     # (rule id, subject key) -> when it last fired

    def set_rules(self, rules: Iterable[AlertRule]) -> None:
        self.rules = list(rules)
        ids = {r.id for r in self.rules}
        self._since = {k: v for k, v in self._since.items() if k[0] in ids}
        self._fired = {k: v for k, v in self._fired.items() if k[0] in ids}

    def update(self, now: float, system: dict[str, Optional[float]], processes: Iterable,
               cpu_divisor: float = 1.0) -> list[Alert]:
        """system: metric -> value in the rule's unit (None = unknown).
        processes: ProcInfo-like objects (pid, name, app, started, cpu as % of one core, memory in bytes, gpu).
        cpu_divisor: 1 when 100% means one core, the number of cores when 100% means the whole computer."""
        alerts: list[Alert] = []
        seen: set[tuple] = set()
        processes = list(processes)
        for rule in self.rules:
            if not rule.enabled:
                continue
            if rule.scope == "system":
                value = system.get(rule.metric)
                key = (rule.id, "")
                if value is not None and value >= rule.threshold:
                    seen.add(key)
                    alert = self._check(rule, key, now, value, "", None)
                    if alert:
                        alerts.append(alert)
                continue
            needle = rule.match.strip().lower()
            for proc in processes:
                if needle and needle not in proc.name.lower() and needle not in proc.app.lower():
                    continue
                value = _process_value(rule.metric, proc, cpu_divisor)
                if value is None or value < rule.threshold:
                    continue
                key = (rule.id, proc.pid, proc.started)
                seen.add(key)
                alert = self._check(rule, key, now, value, proc.name, proc.pid)
                if alert:
                    alerts.append(alert)
        for key in list(self._since):
            if key not in seen:
                del self._since[key]
        for key, at in list(self._fired.items()):
            if key not in seen and now - at > self.COOLDOWN:
                del self._fired[key]
        return alerts

    def _check(self, rule: AlertRule, key: tuple, now: float, value: float, subject: str,
               pid: Optional[int]) -> Optional[Alert]:
        since = self._since.setdefault(key, now)
        if now - since < rule.seconds:
            return None
        last = self._fired.get(key)
        if last is not None and (last >= since or now - last < self.COOLDOWN):
            return None
        self._fired[key] = now
        return Alert(rule=rule, value=value, ts=now, subject=subject, pid=pid)


def _process_value(metric: str, proc, cpu_divisor: float) -> Optional[float]:
    if metric == "proc_cpu":
        return proc.cpu / max(1.0, cpu_divisor)
    if metric == "proc_mem":
        return proc.memory / GB
    if metric == "proc_gpu":
        return proc.gpu
    return None
