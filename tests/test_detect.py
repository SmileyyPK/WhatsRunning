"""Spike detection: a settled app that suddenly uses much more CPU or memory is reported once."""

import unittest

from whatsrunning.engine.detect import GB, SpikeDetector


class SpikeTest(unittest.TestCase):
    def feed(self, detector, start, end, cpu, memory=GB, app="Editor", step=2):
        found = []
        for now in range(start, end, step):
            found += detector.update(float(now), [(app, cpu, memory)])
        return found

    def test_cpu_spike_after_quiet_period(self):
        detector = SpikeDetector()
        self.assertEqual(self.feed(detector, 0, 600, 3), [])
        spikes = self.feed(detector, 600, 640, 180)
        self.assertEqual(len(spikes), 1)
        self.assertEqual((spikes[0].app, spikes[0].kind), ("Editor", "cpu"))
        self.assertLess(spikes[0].before, 20)

    def test_new_app_is_not_a_spike(self):
        detector = SpikeDetector()
        self.assertEqual(self.feed(detector, 0, 100, 300), [])

    def test_steady_heavy_app_is_not_a_spike(self):
        detector = SpikeDetector()
        self.feed(detector, 0, 2000, 150)
        self.assertEqual(self.feed(detector, 2000, 2100, 160), [])

    def test_reported_once_per_cooldown(self):
        detector = SpikeDetector()
        self.feed(detector, 0, 600, 3)
        self.assertEqual(len(self.feed(detector, 600, 900, 200)), 1)

    def test_memory_spike(self):
        detector = SpikeDetector()
        self.feed(detector, 0, 300, 1, memory=1 * GB)
        spikes = self.feed(detector, 300, 330, 1, memory=3 * GB)
        self.assertEqual([s.kind for s in spikes], ["memory"])
        self.assertEqual(spikes[0].before, 1 * GB)

    def test_small_memory_growth_is_ignored(self):
        detector = SpikeDetector()
        self.feed(detector, 0, 300, 1, memory=200 * 1024 ** 2)
        self.assertEqual(self.feed(detector, 300, 330, 1, memory=900 * 1024 ** 2), [])


if __name__ == "__main__":
    unittest.main()
