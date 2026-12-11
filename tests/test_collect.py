"""Collectors: pure parsers for both systems, plus a real sample on whatever system runs the tests."""

import sys
import unittest

from whatsrunning.collect import gpu, procs, startup, system


class ProcessParsingTest(unittest.TestCase):
    def test_app_name(self):
        exe = "/Applications/Google Chrome.app/Contents/Frameworks/x.framework/Helpers/Chrome Helper.app/Contents/MacOS/h"
        self.assertEqual(procs.app_name("Chrome Helper", exe, "darwin"), "Google Chrome")
        self.assertEqual(procs.app_name("launchd", "/sbin/launchd", "darwin"), "launchd")
        self.assertEqual(procs.app_name("chrome.exe", r"C:\Program Files\Google\chrome.exe", "win32"), "chrome")
        self.assertEqual(procs.app_name("System", "", "win32"), "System")

    def test_ps_time_and_output(self):
        self.assertEqual(procs.parse_ps_time("78:00.61"), 4680.61)
        self.assertEqual(procs.parse_ps_time("1:02:03"), 3723)
        self.assertEqual(procs.parse_ps_time("2-01:02:03"), 2 * 86400 + 3723)
        self.assertIsNone(procs.parse_ps_time("soon"))
        parsed = procs.parse_ps("    1  78:00.61  12352\n  399   1:00.00   800\nbad line\n")
        self.assertEqual(parsed, {1: (4680.61, 12352 * 1024), 399: (60.0, 800 * 1024)})


class GpuParsingTest(unittest.TestCase):
    APPLE = ({"IOClass": "AGXAcceleratorG16G", "model": "Apple M4",
              "PerformanceStatistics": {"Device Utilization %": 82, "In use system memory": 1554169856}},
             [{"IOUserClientCreator": "pid 399, WindowServer", "AppUsage": [{"accumulatedGPUTime": 100},
                                                                            {"accumulatedGPUTime": 50}]},
              {"IOUserClientCreator": "pid 399, WindowServer", "AppUsage": [{"accumulatedGPUTime": 10}]},
              {"IOUserClientCreator": "pid 7, Game", "AppUsage": []},
              {"AppUsage": [{"accumulatedGPUTime": 5}]}])
    RADEON = ({"IOClass": "AMDRadeonX6000", "model": b"AMD Radeon Pro 5500M\x00",
               "PerformanceStatistics": {"GPU Activity(%)": 12, "vramUsedBytes": 1000, "vramFreeBytes": 3000}}, [])

    def test_mac_adapters(self):
        apple, radeon = gpu.mac_adapters([self.APPLE, self.RADEON])
        self.assertEqual((apple.name, apple.util, apple.shared, apple.mem_total), ("Apple M4", 82, True, None))
        self.assertEqual((radeon.name, radeon.util, radeon.mem_used, radeon.mem_total),
                         ("AMD Radeon Pro 5500M", 12, 1000, 4000))

    def test_mac_gpu_time_per_pid(self):
        self.assertEqual(gpu.mac_gpu_time([self.APPLE]), {399: 160})

    def test_windows_engines_like_task_manager(self):
        luid = "luid_0x00000000_0x0000D1B5"
        values = {
            f"pid_10_{luid}_phys_0_eng_0_engtype_3D": 30.0,
            f"pid_20_{luid}_phys_0_eng_0_engtype_3D": 25.0,
            f"pid_20_{luid}_phys_0_eng_3_engtype_VideoDecode": 40.0,
            f"pid_30_{luid}_phys_0_eng_0_engtype_3D": None,
        }
        adapters, per_pid = gpu.win_engine_load(values)
        self.assertEqual(adapters, {"0x00000000_0x0000D1B5": 55.0})
        self.assertEqual(per_pid, {10: 30.0, 20: 40.0})

    def test_windows_memory(self):
        values = {"luid_0x00000000_0x0000D1B5_phys_0": 2048.0,
                  "pid_44_luid_0x00000000_0x0000D1B5_phys_0": 512.0}
        adapters, per_pid = gpu.win_memory(values)
        self.assertEqual(adapters, {"0x00000000_0x0000D1B5": 2560})
        self.assertEqual(per_pid, {44: 512})

    def test_main_adapter_is_the_busiest(self):
        reading = gpu.GpuReading(adapters=[gpu.GpuAdapter("idle", 1.0), gpu.GpuAdapter("busy", 70.0)])
        self.assertEqual(reading.main.name, "busy")
        self.assertIsNone(gpu.GpuReading().main)


class StartupParsingTest(unittest.TestCase):
    def test_launchctl_disabled(self):
        out = '\tdisabled services = {\n\t\t"a.b" => disabled\n\t\t"c.d" => enabled\n\t\t"e.f" => true\n\t}'
        self.assertEqual(startup.parse_disabled(out), {"a.b", "e.f"})

    def test_launchd_item(self):
        data = {"Label": "com.example.helper", "ProgramArguments": ["/Applications/Example.app/Contents/MacOS/x",
                                                                    "--quiet"], "RunAtLoad": True}
        item = startup.launchd_item(data, "/Library/LaunchAgents/x.plist", "launch_agent", "all", set())
        self.assertEqual((item.name, item.automatic, item.enabled), ("Example", True, True))
        self.assertIn("--quiet", item.command)
        off = startup.launchd_item(data, "p", "launch_agent", "all", {"com.example.helper"})
        self.assertFalse(off.enabled)
        demand = startup.launchd_item({"Label": "x", "Program": "/usr/bin/x"}, "p", "launch_daemon", "system", set())
        self.assertFalse(demand.automatic)
        keep = startup.launchd_item({"Label": "y", "KeepAlive": {"SuccessfulExit": False}}, "p", "launch_agent",
                                    "user", set())
        self.assertTrue(keep.automatic)

    def test_windows_helpers(self):
        self.assertTrue(startup.approved_enabled(None))
        self.assertTrue(startup.approved_enabled(bytes([2, 0, 0])))
        self.assertFalse(startup.approved_enabled(bytes([3, 0, 0])))
        self.assertEqual(startup.program_from_command('"C:\\Program Files\\App\\app.exe" --min'),
                         "C:\\Program Files\\App\\app.exe")
        self.assertEqual(startup.program_from_command("C:\\Tools\\run.exe /s"), "C:\\Tools\\run.exe")
        self.assertTrue(startup.windows_service_visible('"C:\\Program Files\\X\\svc.exe"', "C:\\Windows"))
        self.assertFalse(startup.windows_service_visible("C:\\Windows\\system32\\svchost.exe -k x", "C:\\Windows"))

    def test_sorting_puts_automatic_first(self):
        items = [startup.StartupItem("1", "b", "", "folder", "user", True, False),
                 startup.StartupItem("2", "a", "", "folder", "user", False, True),
                 startup.StartupItem("3", "c", "", "folder", "user", True, True)]
        self.assertEqual([i.key for i in startup.sort_items(items)], ["3", "2", "1"])


class SystemHelpersTest(unittest.TestCase):
    def test_visible_disks(self):
        self.assertTrue(system.visible_disk("/", "apfs", "rw", "darwin"))
        self.assertTrue(system.visible_disk("/Volumes/USB", "msdos", "rw,nosuid", "darwin"))
        self.assertFalse(system.visible_disk("/Volumes/Installer", "hfs", "ro,nosuid", "darwin"))
        self.assertFalse(system.visible_disk("/System/Volumes/VM", "apfs", "rw", "darwin"))
        self.assertTrue(system.visible_disk("C:\\", "NTFS", "rw,fixed", "win32"))
        self.assertFalse(system.visible_disk("D:\\", "", "cdrom", "win32"))

    def test_loopback(self):
        self.assertTrue(system.is_loopback("lo0"))
        self.assertTrue(system.is_loopback("Loopback Pseudo-Interface 1"))
        self.assertFalse(system.is_loopback("en0"))
        self.assertFalse(system.is_loopback("local area connection"))


class RealSampleTest(unittest.TestCase):
    """Runs the real collectors on the test machine (macOS or Windows on CI): no crash, sane numbers."""

    def test_system_and_processes(self):
        import time
        sampler = system.SystemSampler()
        processes = procs.ProcessSampler()
        processes.sample()
        time.sleep(0.5)
        s = sampler.sample()
        found = processes.sample(s.gpu)
        self.assertGreater(s.ram_total, 0)
        self.assertTrue(0 <= s.cpu <= 100)
        self.assertGreater(len(found), 5)
        self.assertTrue(any(p.pid == __import__("os").getpid() for p in found))
        self.assertTrue(all(p.cpu >= 0 for p in found))

    def test_startup_scan_does_not_fail(self):
        items = startup.scan()
        self.assertIsInstance(items, list)

    @unittest.skipUnless(sys.platform in ("darwin", "win32"), "GPU readers exist for macOS and Windows")
    def test_gpu_reader_never_raises(self):
        reader = gpu.create()
        reader.sample()
        self.assertIsInstance(reader.sample(), gpu.GpuReading)


if __name__ == "__main__":
    unittest.main()
