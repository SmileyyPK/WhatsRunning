"""Alert rules: fire once after the full duration, again only after dropping below and a cooldown."""

import unittest

from whatsrunning.engine.alerts import GB, AlertEngine, AlertRule, default_rules

from .helpers import proc


class ProcessRuleTest(unittest.TestCase):
    def setUp(self):
        self.engine = AlertEngine([AlertRule("proc_cpu", 90, 30, id="cpu")])

    def run_for(self, start, end, cpu, step=1, **kw):
        fired = []
        for now in range(start, end, step):
            fired += self.engine.update(now, {}, [proc(cpu=cpu, **kw)])
        return fired

    def test_fires_once_after_the_whole_duration(self):
        self.assertEqual(self.run_for(0, 30, 95), [])
        fired = self.run_for(30, 120, 95)
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0].subject, "app")
        self.assertEqual(fired[0].pid, 100)

    def test_a_dip_restarts_the_clock(self):
        self.run_for(0, 20, 95)
        self.run_for(20, 21, 10)
        self.assertEqual(self.run_for(21, 50, 95), [])
        self.assertEqual(len(self.run_for(50, 53, 95)), 1)

    def test_fires_again_only_after_cooldown(self):
        self.assertEqual(len(self.run_for(0, 40, 95)), 1)
        self.run_for(40, 41, 10)
        self.assertEqual(self.run_for(41, 100, 95), [])      # still within the 5-minute cooldown
        self.run_for(100, 101, 10)
        self.assertEqual(len(self.run_for(400, 440, 95)), 1)

    def test_cpu_divisor_for_whole_computer_mode(self):
        fired = []
        for now in range(0, 40):
            fired += self.engine.update(now, {}, [proc(cpu=950)], cpu_divisor=10)
        self.assertEqual(len(fired), 1)
        self.assertAlmostEqual(fired[0].value, 95)

    def test_name_filter(self):
        self.engine.set_rules([AlertRule("proc_cpu", 90, 1, match="chrome", id="c")])
        fired = []
        for now in range(0, 5):
            fired += self.engine.update(now, {}, [proc(pid=1, name="Safari", cpu=99),
                                                  proc(pid=2, name="Google Chrome Helper", app="Google Chrome",
                                                       cpu=99)])
        self.assertEqual([a.pid for a in fired], [2])

    def test_memory_in_gigabytes(self):
        self.engine.set_rules([AlertRule("proc_mem", 4, 1, id="m")])
        fired = []
        for now in range(0, 3):
            fired += self.engine.update(now, {}, [proc(memory=5 * GB)])
        self.assertAlmostEqual(fired[0].value, 5)


class SystemRuleTest(unittest.TestCase):
    def test_system_rule_and_unknown_values(self):
        engine = AlertEngine([AlertRule("sys_ram", 90, 10, id="ram"), AlertRule("sys_vram", 50, 1, id="vram")])
        fired = []
        for now in range(0, 15):
            fired += engine.update(now, {"sys_ram": 92.0, "sys_vram": None}, [])
        self.assertEqual([a.rule.id for a in fired], ["ram"])
        self.assertEqual(fired[0].subject, "")

    def test_disabled_rule_never_fires(self):
        engine = AlertEngine([AlertRule("sys_cpu", 10, 1, enabled=False)])
        self.assertEqual([a for now in range(5) for a in engine.update(now, {"sys_cpu": 99.0}, [])], [])


class RuleDataTest(unittest.TestCase):
    def test_round_trip_and_bad_input(self):
        rule = AlertRule("proc_gpu", 70, 15, match="game")
        self.assertEqual(AlertRule.from_dict(rule.to_dict()), rule)
        self.assertIsNone(AlertRule.from_dict({"metric": "nope"}))
        self.assertIsNone(AlertRule.from_dict({"metric": "sys_cpu", "threshold": "x"}))
        self.assertIsNone(AlertRule.from_dict("text"))

    def test_default_rules_include_the_classic_one(self):
        cpu = next(r for r in default_rules() if r.metric == "proc_cpu")
        self.assertEqual((cpu.threshold, cpu.seconds, cpu.enabled), (90, 30, True))


if __name__ == "__main__":
    unittest.main()
