"""The history database (SQLite): what the computer and every app did, events, and known startup items.

Tables
    system         one row per 10 s: CPU (average and peak), RAM %, GPU %, GPU memory, disk and network rates
    apps           one row per app per minute: CPU, memory, GPU, disk bytes, number of processes
    events         alerts, spikes and startup changes
    startup_known  every startup item seen so far (to notice new ones)

The collector thread writes and the window reads, so one connection is shared behind a lock (WAL mode keeps
reads fast while writing). Rows older than the retention period are deleted by prune().
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .aggregate import AppRow, SystemRow

SCHEMA = """
CREATE TABLE IF NOT EXISTS system (
    ts INTEGER PRIMARY KEY, cpu REAL, cpu_max REAL, ram REAL, gpu REAL, vram INTEGER,
    disk_read REAL, disk_write REAL, net_up REAL, net_down REAL);
CREATE TABLE IF NOT EXISTS apps (
    ts INTEGER, app TEXT, cpu REAL, cpu_max REAL, memory INTEGER, gpu REAL, disk INTEGER, processes INTEGER,
    PRIMARY KEY (ts, app));
CREATE INDEX IF NOT EXISTS apps_by_app ON apps (app, ts);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, subject TEXT, value REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS events_by_ts ON events (ts);
CREATE TABLE IF NOT EXISTS startup_known (key TEXT PRIMARY KEY, name TEXT, first_seen REAL);
"""


@dataclass
class Event:
    id: int
    ts: float
    kind: str        # alert | spike | startup_new | startup_gone
    subject: str     # process, app or startup item name ("" for the whole computer)
    value: float
    detail: dict


@dataclass
class Point:
    ts: int
    cpu: float
    cpu_max: float
    ram: float
    gpu: Optional[float]
    vram: Optional[float]
    disk_read: float
    disk_write: float
    net_up: float
    net_down: float


class History:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        with self._lock:
            try:
                self._db.execute("PRAGMA journal_mode=WAL")
            except sqlite3.DatabaseError:
                pass
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(SCHEMA)
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- writing ---------------------------------------------------------------------------------------------

    def add(self, system: Sequence[SystemRow], apps: Sequence[AppRow]) -> None:
        if not system and not apps:
            return
        with self._lock:
            self._db.executemany(
                "INSERT OR REPLACE INTO system VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(r.ts, r.cpu, r.cpu_max, r.ram, r.gpu, r.vram, r.disk_read, r.disk_write, r.net_up, r.net_down)
                 for r in system])
            self._db.executemany(
                "INSERT OR REPLACE INTO apps VALUES (?,?,?,?,?,?,?,?)",
                [(r.ts, r.app, r.cpu, r.cpu_max, r.memory, r.gpu, r.disk, r.processes) for r in apps])
            self._db.commit()

    def add_event(self, kind: str, subject: str = "", value: float = 0.0, detail: Optional[dict] = None,
                  ts: Optional[float] = None) -> Event:
        ts = time.time() if ts is None else ts
        detail = detail or {}
        with self._lock:
            cursor = self._db.execute("INSERT INTO events (ts, kind, subject, value, detail) VALUES (?,?,?,?,?)",
                                      (ts, kind, subject, value, json.dumps(detail, ensure_ascii=False)))
            self._db.commit()
            return Event(int(cursor.lastrowid), ts, kind, subject, value, detail)

    def prune(self, keep_days: float, now: Optional[float] = None) -> None:
        cutoff = (time.time() if now is None else now) - keep_days * 86400
        with self._lock:
            for table in ("system", "apps", "events"):
                self._db.execute(f"DELETE FROM {table} WHERE ts < ?", (cutoff,))
            self._db.commit()

    def clear(self) -> None:
        with self._lock:
            for table in ("system", "apps", "events"):
                self._db.execute(f"DELETE FROM {table}")
            self._db.commit()
            self._db.execute("VACUUM")

    def clear_events(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM events")
            self._db.commit()

    # --- startup items ----------------------------------------------------------------------------------------

    def known_startup(self) -> dict[str, float]:
        with self._lock:
            return {k: t for k, t in self._db.execute("SELECT key, first_seen FROM startup_known")}

    def remember_startup(self, items: Iterable[tuple[str, str]], ts: Optional[float] = None) -> None:
        ts = time.time() if ts is None else ts
        with self._lock:
            self._db.executemany("INSERT OR IGNORE INTO startup_known VALUES (?,?,?)",
                                 [(key, name, ts) for key, name in items])
            self._db.commit()

    def forget_startup(self, keys: Iterable[str]) -> None:
        with self._lock:
            self._db.executemany("DELETE FROM startup_known WHERE key = ?", [(k,) for k in keys])
            self._db.commit()

    # --- reading ----------------------------------------------------------------------------------------------

    def events(self, since: float = 0.0, until: Optional[float] = None, limit: int = 500,
               kinds: Optional[Sequence[str]] = None) -> list[Event]:
        query = "SELECT id, ts, kind, subject, value, detail FROM events WHERE ts >= ? AND ts <= ?"
        args: list = [since, until if until is not None else 1e18]
        if kinds:
            query += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        query += " ORDER BY ts DESC, id DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(query, args).fetchall()
        return [Event(i, ts, kind, subject or "", value or 0.0, _json(detail)) for i, ts, kind, subject, value, detail
                in rows]

    def system(self, start: float, end: float, step: int) -> list[Point]:
        """System history from start to end, averaged into buckets of `step` seconds (peaks kept)."""
        with self._lock:
            rows = self._db.execute(
                """SELECT CAST(ts / ? AS INTEGER) * ?, AVG(cpu), MAX(cpu_max), AVG(ram), AVG(gpu), AVG(vram),
                          AVG(disk_read), AVG(disk_write), AVG(net_up), AVG(net_down)
                   FROM system WHERE ts >= ? AND ts < ? GROUP BY 1 ORDER BY 1""",
                (step, step, start, end)).fetchall()
        return [Point(*row) for row in rows]

    def top_apps(self, start: float, end: float, limit: int = 8, by: str = "cpu") -> list[tuple[str, float, float]]:
        """Apps that used the most in this period: (app, average CPU %, average memory bytes).

        Averages are over the recorded minutes (when WhatsRunning was running), not the whole period."""
        order = {"cpu": "SUM(cpu)", "memory": "SUM(memory)", "gpu": "SUM(gpu)", "disk": "SUM(disk)"}[by]
        with self._lock:
            recorded = self._db.execute("SELECT COUNT(DISTINCT ts) FROM apps WHERE ts >= ? AND ts < ?",
                                        (start, end)).fetchone()[0]
            minutes = max(1.0, float(recorded or 0))
            rows = self._db.execute(
                f"""SELECT app, SUM(cpu), SUM(memory) FROM apps WHERE ts >= ? AND ts < ?
                    GROUP BY app ORDER BY {order} DESC LIMIT ?""", (start, end, limit)).fetchall()
        return [(app, cpu / minutes, memory / minutes) for app, cpu, memory in rows]

    def app_series(self, apps: Sequence[str], start: float, end: float, step: int) -> dict[str, dict[int, float]]:
        """CPU of these apps per bucket: {app: {bucket start: average CPU %}} (missing minutes count as 0)."""
        if not apps:
            return {}
        recorded = self._recorded_minutes(start, end, step)
        with self._lock:
            rows = self._db.execute(
                f"""SELECT app, CAST(ts / ? AS INTEGER) * ?, SUM(cpu) FROM apps
                    WHERE ts >= ? AND ts < ? AND app IN ({','.join('?' * len(apps))}) GROUP BY 1, 2""",
                (step, step, start, end, *apps)).fetchall()
        result: dict[str, dict[int, float]] = {app: {} for app in apps}
        for app, bucket, cpu in rows:
            result[app][int(bucket)] = cpu / recorded.get(int(bucket), 1)
        return result

    def _recorded_minutes(self, start: float, end: float, step: int) -> dict[int, int]:
        """Bucket start -> minutes WhatsRunning recorded in it. Averages divide by these, so a bucket with only
        two recorded minutes is not diluted by the eight minutes the app was not running."""
        with self._lock:
            rows = self._db.execute(
                """SELECT CAST(ts / ? AS INTEGER) * ?, COUNT(DISTINCT ts) FROM apps
                   WHERE ts >= ? AND ts < ? GROUP BY 1""", (step, step, start, end)).fetchall()
        return {int(bucket): max(1, int(count)) for bucket, count in rows}

    def busiest_at(self, start: float, end: float, limit: int = 3) -> list[tuple[str, float, float]]:
        """The apps that used the most CPU in a short period (for the timeline tooltip)."""
        return self.top_apps(start, end, limit)

    def app_history(self, app: str, start: float, end: float, step: int) -> list[tuple[int, float, float, float]]:
        """One app over time: (bucket start, CPU %, memory bytes, GPU %)."""
        recorded = self._recorded_minutes(start, end, step)
        with self._lock:
            rows = self._db.execute(
                """SELECT CAST(ts / ? AS INTEGER) * ?, SUM(cpu), AVG(memory), SUM(gpu) FROM apps
                   WHERE app = ? AND ts >= ? AND ts < ? GROUP BY 1 ORDER BY 1""",
                (step, step, app, start, end)).fetchall()
        return [(int(b), cpu / recorded.get(int(b), 1), memory or 0.0, gpu / recorded.get(int(b), 1))
                for b, cpu, memory, gpu in rows]

    def app_rows(self, start: float, end: float) -> list[AppRow]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM apps WHERE ts >= ? AND ts < ? ORDER BY ts, cpu DESC",
                                    (start, end)).fetchall()
        return [AppRow(*row) for row in rows]

    def system_rows(self, start: float, end: float) -> list[SystemRow]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM system WHERE ts >= ? AND ts < ? ORDER BY ts",
                                    (start, end)).fetchall()
        return [SystemRow(*row) for row in rows]

    def oldest(self) -> Optional[float]:
        with self._lock:
            row = self._db.execute("SELECT MIN(ts) FROM system").fetchone()
        return row[0] if row and row[0] is not None else None


def _json(text: str) -> dict:
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
