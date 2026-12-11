"""Settings: defaults, saving and loading, broken files."""

import json
import tempfile
import unittest
from pathlib import Path

from whatsrunning.engine.alerts import AlertRule
from whatsrunning.settings import Settings


class SettingsTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = Settings(language="pl", interval=5.0, cpu_mode="total", retention_days=30,
                                notifications=False, rules=[AlertRule("sys_cpu", 80, 20, match="", id="x")])
            settings.save(path)
            loaded = Settings.load(path)
            self.assertEqual(loaded.to_dict(), settings.to_dict())

    def test_missing_and_broken_files_give_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(Settings.load(Path(folder) / "none.json").interval, 2.0)
            broken = Path(folder) / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            self.assertEqual(Settings.load(broken).language, "en")
            odd = Path(folder) / "odd.json"
            odd.write_text(json.dumps({"interval": 3, "language": "de", "retention_days": 99, "cpu_mode": "x",
                                       "rules": [{"metric": "bad"}, {"metric": "sys_ram", "threshold": 80}]}),
                           encoding="utf-8")
            loaded = Settings.load(odd)
            self.assertEqual((loaded.interval, loaded.language, loaded.retention_days), (2.0, "en", 7))
            self.assertEqual([r.metric for r in loaded.rules], ["sys_ram"])

    def test_defaults_have_rules(self):
        self.assertTrue(Settings().rules)


if __name__ == "__main__":
    unittest.main()
