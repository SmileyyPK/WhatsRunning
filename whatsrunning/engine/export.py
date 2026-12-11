"""Reports for a chosen period, as JSON (one file) or CSV (one file per table).

JSON: {"app", "version", "generated", "from", "to", "computer", "summary", "system", "apps", "events", "startup"}
CSV:  <name>.csv (computer every 10 s), <name>-apps.csv (apps per minute), <name>-events.csv, <name>-startup.csv

Times are written twice: as a Unix timestamp (for scripts) and as local time (for people and spreadsheets).
"""

from __future__ import annotations

import csv
import json
import platform
import time
from dataclasses import asdict
from pathlib import Path
from typing import Iterable, Optional

from .. import __version__, fmt
from .history import History

SYSTEM_FIELDS = ["ts", "time", "cpu_percent", "cpu_peak_percent", "ram_percent", "gpu_percent", "gpu_memory_bytes",
                 "disk_read_bytes_per_s", "disk_write_bytes_per_s", "net_up_bytes_per_s", "net_down_bytes_per_s"]
APP_FIELDS = ["ts", "time", "app", "cpu_percent_of_core", "cpu_peak_percent_of_core", "memory_bytes", "gpu_percent",
              "disk_bytes", "processes"]
EVENT_FIELDS = ["ts", "time", "kind", "subject", "value", "detail"]
STARTUP_FIELDS = ["name", "kind", "scope", "enabled", "automatic", "command", "path"]


def build(history: History, start: float, end: float, startup: Iterable = (),
          computer: Optional[dict] = None) -> dict:
    system = [_round({"ts": r.ts, "time": fmt.stamp(r.ts), "cpu_percent": r.cpu, "cpu_peak_percent": r.cpu_max,
                      "ram_percent": r.ram, "gpu_percent": r.gpu, "gpu_memory_bytes": r.vram,
                      "disk_read_bytes_per_s": r.disk_read, "disk_write_bytes_per_s": r.disk_write,
                      "net_up_bytes_per_s": r.net_up, "net_down_bytes_per_s": r.net_down})
              for r in history.system_rows(start, end)]
    apps = [_round({"ts": r.ts, "time": fmt.stamp(r.ts), "app": r.app, "cpu_percent_of_core": r.cpu,
                    "cpu_peak_percent_of_core": r.cpu_max, "memory_bytes": r.memory, "gpu_percent": r.gpu,
                    "disk_bytes": r.disk, "processes": r.processes})
            for r in history.app_rows(start, end)]
    events = [{"ts": round(e.ts, 3), "time": fmt.stamp(e.ts), "kind": e.kind, "subject": e.subject,
               "value": round(e.value, 2), "detail": e.detail}
              for e in reversed(history.events(start, end, limit=100000))]
    startup_rows = [{k: v for k, v in asdict(item).items() if k in STARTUP_FIELDS} for item in startup]
    top = history.top_apps(start, end, limit=10)
    summary = {
        "samples": len(system),
        "cpu_average_percent": _avg([r["cpu_percent"] for r in system]),
        "cpu_peak_percent": max((r["cpu_peak_percent"] for r in system), default=None),
        "ram_average_percent": _avg([r["ram_percent"] for r in system]),
        "gpu_average_percent": _avg([r["gpu_percent"] for r in system if r["gpu_percent"] is not None]),
        "top_apps_by_cpu": [{"app": app, "cpu_percent_of_core": round(cpu, 2), "memory_bytes": int(memory)}
                            for app, cpu, memory in top],
        "alerts": sum(1 for e in events if e["kind"] == "alert"),
        "spikes": sum(1 for e in events if e["kind"] == "spike"),
    }
    return {"app": "WhatsRunning", "version": __version__, "generated": fmt.stamp(time.time()),
            "from": fmt.stamp(start), "to": fmt.stamp(end), "computer": computer or computer_info(),
            "summary": summary, "system": system, "apps": apps, "events": events, "startup": startup_rows}


def computer_info() -> dict:
    import psutil
    return {"system": platform.system(), "release": platform.release(), "machine": platform.machine(),
            "cpu_cores": psutil.cpu_count(logical=True), "memory_bytes": int(psutil.virtual_memory().total)}


def write_json(report: dict, path: Path | str) -> list[Path]:
    path = Path(path)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return [path]


def write_csv(report: dict, path: Path | str) -> list[Path]:
    """Writes the four tables next to each other; returns the files written."""
    path = Path(path)
    stem = path.with_suffix("")
    files = [
        (path, SYSTEM_FIELDS, report["system"]),
        (Path(f"{stem}-apps.csv"), APP_FIELDS, report["apps"]),
        (Path(f"{stem}-events.csv"), EVENT_FIELDS,
         [dict(e, detail=json.dumps(e["detail"], ensure_ascii=False)) for e in report["events"]]),
        (Path(f"{stem}-startup.csv"), STARTUP_FIELDS, report["startup"]),
    ]
    written = []
    for file, fields, rows in files:
        # utf-8-sig: Excel on Windows then reads Polish letters correctly
        with open(file, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
        written.append(file)
    return written


def _round(row: dict) -> dict:
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()}


def _avg(values: list) -> Optional[float]:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 2) if values else None
