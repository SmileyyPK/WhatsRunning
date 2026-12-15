"""Both languages have the same texts, with the same {placeholders}, and every key used in the code exists."""

import re
import string
import unittest
from pathlib import Path

from whatsrunning import i18n

PACKAGE = Path(i18n.__file__).parent


def placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


class TextsTest(unittest.TestCase):
    def test_same_keys_and_placeholders(self):
        en, pl = i18n.STRINGS["en"], i18n.STRINGS["pl"]
        self.assertEqual(set(en) - set(pl), set())
        self.assertEqual(set(pl) - set(en), set())
        for key in en:
            with self.subTest(key=key):
                self.assertEqual(placeholders(en[key]), placeholders(pl[key]))
                self.assertTrue(pl[key].strip())

    def test_every_literal_key_in_code_exists(self):
        used = set()
        for path in PACKAGE.rglob("*.py"):
            if path.name == "selfupdate.py":  # ma własne teksty EN/PL (selfupdate.t)
                continue
            used |= set(re.findall(r"""(?<!selfupdate\.)\bt\(\s*["']([a-z_]+\.[a-z0-9_.]+)["']""",
                                   path.read_text(encoding="utf-8")))
        used |= {"proc.reveal_win", "startup.when.login"}
        missing = sorted(k for k in used if k not in i18n.STRINGS["en"])
        self.assertEqual(missing, [])

    def test_generated_keys_exist(self):
        from whatsrunning.engine.alerts import METRICS
        from whatsrunning.ui.timeline import RANGES
        keys = [f"rule.metric.{m}" for m in METRICS] + [f"timeline.range.{r}" for r in RANGES]
        keys += [f"startup.kind.{k}" for k in ("launch_agent", "launch_daemon", "registry", "folder", "service")]
        keys += [f"startup.scope.{s}" for s in ("user", "all", "system")]
        keys += [f"notify.{k}" for k in ("alert", "spike", "startup_new")]
        keys += [f"alerts.filter.{k}" for k in ("all", "alerts", "spikes", "startup")]
        keys += [f"col.{c}" for c in ("name", "cpu", "memory", "gpu", "vram", "disk", "pid", "user", "count")]
        keys += [f"nav.{s}" for s in ("overview", "processes", "timeline", "alerts", "startup", "settings")]
        self.assertEqual([k for k in keys if k not in i18n.STRINGS["en"]], [])

    def test_switching_and_fallback(self):
        i18n.set_language("pl")
        self.assertEqual(i18n.t("nav.timeline"), "Oś czasu")
        i18n.set_language("xx")
        self.assertEqual(i18n.language(), "en")
        self.assertEqual(i18n.t("no.such.key"), "no.such.key")


if __name__ == "__main__":
    unittest.main()
