"""Aggregation into history rows, the SQLite history and the CSV/JSON export."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from whatsrunning.collect.startup import StartupItem
from whatsrunning.engine import export
from whatsrunning.engine.aggregate import MB, Aggregator, AppRow, keep_apps
from whatsrunning.engine.history import History

from .helpers import proc, sample

T0 = 1_800_000_000  # a round minute


def filled_history(minutes=3):
    """History with `minutes` minutes of samples every 2 s: Editor busy, Idle quiet."""
    history = History(":memory:")
    aggregator = Aggregator()
    for second in range(0, minutes * 60 + 2, 2):
        ts = T0 + second
        procs = [proc(pid=1, name="Editor", cpu=50, memory=800 * MB, read=1 * MB),
                 proc(pid=2, name="Editor Helper", app="Editor", cpu=10, memory=200 * MB),
                 proc(pid=3, name="Idle", cpu=0, memory=10 * MB)]
        aggregator.add(ts, sample(ts=ts, cpu=30 + (second % 20)), procs, 2.0)
    aggregator.flush()
    history.add(*aggregator.take())
    return history


class AggregateTest(unittest.TestCase):
    def test_app_rows_add_processes_and_average_over_minute(self):
        history = filled_history(1)
        rows = history.app_rows(T0, T0 + 60)
        editor = [r for r in rows if r.app == "Editor" and r.ts == T0][0]
        self.assertAlmostEqual(editor.cpu, 60)
        self.assertEqual(editor.processes, 2)
        self.assertEqual(editor.memory, 1000 * MB)
        self.assertAlmostEqual(editor.disk, 60 * MB)   # 1 MB/s for 60 s

    def test_system_rows_every_ten_seconds(self):
        history = filled_history(1)
        rows = history.system_rows(T0, T0 + 60)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0].ts, T0)
        self.assertGreaterEqual(rows[0].cpu_max, rows[0].cpu)
        self.assertEqual(rows[0].gpu, 20.0)

    def test_quiet_apps_are_not_kept_when_others_matter(self):
        rows = [AppRow(T0, f"busy{i}", 5.0, 5.0, 300 * MB, 0, 0, 1) for i in range(12)]
        rows.append(AppRow(T0, "quiet", 0.0, 0.0, 1 * MB, 0, 0, 1))
        kept = {r.app for r in keep_apps(rows)}
        self.assertNotIn("quiet", kept)
        self.assertEqual(len(kept), 12)


class HistoryTest(unittest.TestCase):
    def test_bucketed_reads(self):
        history = filled_history(3)
        points = history.system(T0, T0 + 180, 60)
        self.assertEqual(len(points), 3)
        top = history.top_apps(T0, T0 + 180)
        self.assertEqual(top[0][0], "Editor")
        self.assertAlmostEqual(top[0][1], 60, delta=1)
        series = history.app_series(["Editor"], T0, T0 + 180, 60)
        self.assertEqual(len(series["Editor"]), 3)
        self.assertEqual(len(history.app_history("Editor", T0, T0 + 180, 60)), 3)
        self.assertEqual(history.oldest(), T0)

    def test_events_and_prune(self):
        history = History(":memory:")
        history.add_event("alert", "Editor", 95, {"metric": "proc_cpu"}, ts=T0)
        history.add_event("spike", "Game", 200, ts=T0 + 10)
        self.assertEqual([e.kind for e in history.events()], ["spike", "alert"])
        self.assertEqual(history.events(kinds=("alert",))[0].detail, {"metric": "proc_cpu"})
        history.prune(1, now=T0 + 86400 + 5)
        self.assertEqual([e.kind for e in history.events()], ["spike"])
        history.clear_events()
        self.assertEqual(history.events(), [])

    def test_known_startup_items(self):
        history = History(":memory:")
        history.remember_startup([("a", "A"), ("b", "B")], ts=1.0)
        history.remember_startup([("a", "A again")], ts=2.0)
        self.assertEqual(history.known_startup(), {"a": 1.0, "b": 1.0})
        history.forget_startup(["b"])
        self.assertEqual(list(history.known_startup()), ["a"])

    def test_file_database_survives_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sub" / "history.sqlite3"
            history = History(path)
            history.add_event("alert", "X", 1)
            history.close()
            reopened = History(path)
            self.assertEqual(len(reopened.events()), 1)
            reopened.close()   # Windows cannot delete an open database file


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.history = filled_history(2)
        self.history.add_event("alert", "Editor", 95.0, {"metric": "proc_cpu"}, ts=T0 + 30)
        self.startup = [StartupItem("k", "Updater", "/x --y", "launch_agent", "user", True, True, "/x")]
        self.report = export.build(self.history, T0, T0 + 120, self.startup,
                                   computer={"system": "Test"})

    def test_report_contents(self):
        report = self.report
        self.assertEqual(report["app"], "WhatsRunning")
        self.assertEqual(report["summary"]["alerts"], 1)
        self.assertEqual(report["summary"]["top_apps_by_cpu"][0]["app"], "Editor")
        self.assertEqual(len(report["system"]), 12)
        self.assertEqual(report["startup"][0]["name"], "Updater")

    def test_json_and_csv_files(self):
        with tempfile.TemporaryDirectory() as folder:
            files = export.write_json(self.report, Path(folder) / "r.json")
            self.assertEqual(json.loads(files[0].read_text(encoding="utf-8"))["summary"]["alerts"], 1)
            files = export.write_csv(self.report, Path(folder) / "r.csv")
            self.assertEqual([f.name for f in files], ["r.csv", "r-apps.csv", "r-events.csv", "r-startup.csv"])
            with open(files[1], encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["app"], "Editor")
            with open(files[2], encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(json.loads(next(csv.DictReader(handle))["detail"])["metric"], "proc_cpu")


if __name__ == "__main__":
    unittest.main()


class RecordedMinutesTest(unittest.TestCase):
    def test_bucket_average_uses_recorded_minutes_only(self):
        history = filled_history(2)   # 2 recorded minutes (plus the closing one) inside a 10-minute bucket
        points = history.app_history("Editor", T0, T0 + 600, 600)
        self.assertAlmostEqual(points[0][1], 60, delta=1)
        series = history.app_series(["Editor"], T0, T0 + 600, 600)
        self.assertAlmostEqual(series["Editor"][T0], 60, delta=1)
