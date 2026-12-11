"""User settings saved as JSON in paths.config_dir()/settings.json. A missing or broken file gives the defaults."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import i18n, paths
from .engine.alerts import AlertRule, default_rules

INTERVALS = (1.0, 2.0, 5.0)          # seconds between samples
RETENTION = (1, 7, 30)               # days of history
CPU_MODES = ("core", "total")        # 100% = one core (Activity Monitor) | the whole computer (Task Manager)


def settings_path() -> Path:
    return paths.config_dir() / "settings.json"


def default_cpu_mode() -> str:
    return "total" if sys.platform.startswith("win") else "core"


@dataclass
class Settings:
    language: str = i18n.DEFAULT_LANGUAGE
    interval: float = 2.0
    cpu_mode: str = field(default_factory=default_cpu_mode)
    retention_days: int = 7
    notifications: bool = True
    spikes: bool = True
    keep_running: bool = True        # closing the window keeps watching from the tray / menu bar
    launch_at_login: bool = False
    rules: list[AlertRule] = field(default_factory=default_rules)

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "Settings":
        path = path or settings_path()
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        result = cls()
        if data.get("language") in i18n.LANGUAGES:
            result.language = data["language"]
        if data.get("interval") in INTERVALS:
            result.interval = float(data["interval"])
        if data.get("cpu_mode") in CPU_MODES:
            result.cpu_mode = data["cpu_mode"]
        if data.get("retention_days") in RETENTION:
            result.retention_days = int(data["retention_days"])
        for name in ("notifications", "spikes", "keep_running", "launch_at_login"):
            if isinstance(data.get(name), bool):
                setattr(result, name, data[name])
        if isinstance(data.get("rules"), list):
            result.rules = [r for r in (AlertRule.from_dict(item) for item in data["rules"]) if r]
        return result

    def to_dict(self) -> dict:
        return {"language": self.language, "interval": self.interval, "cpu_mode": self.cpu_mode,
                "retention_days": self.retention_days, "notifications": self.notifications, "spikes": self.spikes,
                "keep_running": self.keep_running, "launch_at_login": self.launch_at_login,
                "rules": [r.to_dict() for r in self.rules]}

    def save(self, path: Optional[Path] = None) -> None:
        path = Path(path or settings_path())
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)  # atomic: a crash never leaves half a file
        except OSError:
            pass  # an unwritable settings folder must not break the app
