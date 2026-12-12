"""The collector and the window, without a real screen: a tick writes history, every page builds and refreshes
in both languages, and the event texts read well."""

import unittest
from unittest import mock

import pytest

from whatsrunning.collect.startup import StartupItem
from whatsrunning.engine.history import History
from whatsrunning.monitor import Collector, Snapshot, StartupState, by_app, diff_startup, system_metrics
from whatsrunning.settings import Settings

from .helpers import GB, proc, sample


class MonitorHelpersTest(unittest.TestCase):
    def test_diff_startup(self):
        a = StartupItem("a", "A", "", "folder", "user", True, True)
        b = StartupItem("b", "B", "", "folder", "user", True, True)
        self.assertEqual(diff_startup([a, b], {}), ([], []))          # first scan: nothing is "new"
        self.assertEqual(diff_startup([a, b], {"a": 1.0, "c": 1.0}), ([b], ["c"]))

    def test_system_metrics_and_apps(self):
        metrics = system_metrics(sample(cpu=40, ram_used=12 * GB, vram_total=4 * GB, vram=1 * GB))
        self.assertEqual((metrics["sys_cpu"], metrics["sys_ram"], metrics["sys_vram"], metrics["sys_disk"]),
                         (40, 75.0, 25.0, 50.0))
        self.assertEqual(sorted(by_app([proc(pid=1, app="X", cpu=5), proc(pid=2, app="X", cpu=7)])),
                         [("X", 12, 200 * 1024 ** 2)])


@pytest.mark.usefixtures("qapp")
class CollectorTest(unittest.TestCase):
    def test_tick_emits_snapshot_and_writes_events(self):
        history = History(":memory:")
        settings = Settings(rules=[])
        collector = Collector(settings, history)
        got = []
        collector.snapshot.connect(got.append)
        collector.startup.connect(got.append)
        with mock.patch("whatsrunning.monitor.scan", return_value=[]):
            collector.start()
            collector._timer.stop()
            collector.tick()
            collector.stop()
        snapshots = [g for g in got if isinstance(g, Snapshot)]
        self.assertEqual(len(snapshots), 1)
        self.assertGreater(len(snapshots[0].procs), 5)
        self.assertTrue(any(isinstance(g, StartupState) for g in got))
        self.assertTrue(history.system_rows(0, 2e9))   # stop() flushed the open buckets


@pytest.mark.usefixtures("qapp")
class WindowTest(unittest.TestCase):
    def make(self, language):
        from whatsrunning import i18n
        from whatsrunning.ui.state import LiveState
        from whatsrunning.ui.window import SECTIONS, MainWindow
        i18n.set_language(language)
        settings = Settings(language=language)
        history = History(":memory:")
        history.add_event("alert", "Editor", 97, {"metric": "proc_cpu", "threshold": 90, "seconds": 30, "unit": "%"})
        history.add_event("spike", "Game", 250, {"kind": "cpu", "before": 10})
        live = LiveState(settings)
        with mock.patch.object(Settings, "save"):
            window = MainWindow(live, history, "", lambda: None, lambda: None)
            window.show()
            procs = [proc(pid=1, name="Editor", cpu=95), proc(pid=2, name="Helper", app="Editor", cpu=3)]
            for i in range(3):
                live.add(Snapshot(sample(ts=1000 + i * 2), procs))
            live.set_startup(StartupState([StartupItem("k", "Updater", "/u", "launch_agent", "user", True, True)],
                                          {"k": 5.0}, 1.0))
            for key in SECTIONS:
                window.show_section(key)
                self.assertIs(window.stack.currentWidget(), window.pages[key])
            window.open_process((1, 1000.0))
            self.assertEqual(window.pages["processes"].selected, (1, 1000.0))
            window.pages["processes"].mode.set_value("apps", emit=True)
            self.assertEqual(window.pages["processes"].model.rowCount(), 1)
            window.build()   # language change rebuilds in place
            window.quit_on_close = True
            window.hide()
        return window

    def test_english_and_polish(self):
        for language in ("en", "pl"):
            with self.subTest(language=language):
                self.make(language)

    def test_event_texts(self):
        from whatsrunning.engine.history import Event
        from whatsrunning.ui.overview import describe_event
        alert = Event(1, 0, "alert", "Editor", 97.4,
                      {"metric": "proc_cpu", "threshold": 90, "seconds": 30, "unit": "%"})
        self.assertEqual(describe_event(alert, html=False), "Editor: A process: CPU 97% (limit 90%) for 30 s")
        spike = Event(2, 0, "spike", "Game", 400, {"kind": "cpu", "before": 20})
        self.assertEqual(describe_event(spike, html=False, divisor=4), "Game suddenly uses 100% CPU (usually 5%)")
        memory = Event(3, 0, "alert", "", 92, {"metric": "sys_ram", "threshold": 90, "seconds": 60, "unit": "%"})
        self.assertIn("Computer: memory 92%", describe_event(memory))


if __name__ == "__main__":
    unittest.main()


def test_chart_breaks_the_line_where_history_has_a_hole():
    from whatsrunning.ui.charts import _gap_limit
    assert _gap_limit([0, 10, 20, 30, 100, 110]) == 30   # the 70 s pause is a hole
    assert _gap_limit([0, 10]) is None                    # too few points to tell
