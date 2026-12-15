"""Tests for the host's CPU load (host/cpu.py). Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.host import cpu  # noqa: E402


class CpuLoadTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "stat"
        self.now = 100.0
        self.load = cpu.CpuLoad(self.path, clock=lambda: self.now)

    def stat(self, user: int, idle: int, iowait: int = 0, cores: int = 4) -> None:
        # user nice system idle iowait irq softirq steal guest guest_nice
        lines = [f"cpu  {user} 0 0 {idle} {iowait} 0 0 0 50 0"]
        lines += [f"cpu{n} 0 0 0 0 0 0 0 0 0 0" for n in range(cores)]
        lines += ["intr 12345", "ctxt 678", "btime 1700000000", "processes 99"]
        self.path.write_text("\n".join(lines) + "\n")

    def test_share_of_busy_ticks(self) -> None:
        self.stat(1000, 3000)
        self.assertEqual(self.load.read(), {"pct": None, "cpus": 4})        # first read: nothing to compare yet
        self.now += 1.0
        self.stat(1100, 3300)                                              # 100 busy of 400 ticks
        self.assertEqual(self.load.read()["pct"], 25.0)

    def test_iowait_counts_as_idle(self) -> None:
        self.stat(0, 0)
        self.load.read()
        self.now += 1.0
        self.stat(50, 0, iowait=150)
        self.assertEqual(self.load.read()["pct"], 25.0)

    def test_close_reads_keep_the_last_figure(self) -> None:
        self.stat(0, 0)
        self.load.read()
        self.now += 1.0
        self.stat(200, 200)
        self.assertEqual(self.load.read()["pct"], 50.0)
        self.now += 0.1                                                    # another tab asks at once
        self.stat(400, 200)
        self.assertEqual(self.load.read()["pct"], 50.0)

    def test_unreadable(self) -> None:
        self.assertEqual(self.load.read(), {"pct": None, "cpus": None})
        self.now += 1.0
        self.assertEqual(self.load.read()["pct"], None)

    def test_real_proc_stat(self) -> None:
        if not Path("/proc/stat").exists():
            self.skipTest("no /proc/stat")
        self.assertIsNotNone(cpu.host_ticks(Path("/proc/stat")))


class PackageTempTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.sys = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def hwmon(self, n: int, name: str, sensors: dict[str, int]) -> None:
        d = self.sys / "class/hwmon" / f"hwmon{n}"
        d.mkdir(parents=True)
        (d / "name").write_text(name + "\n")
        for i, (label, milli) in enumerate(sensors.items(), 1):
            (d / f"temp{i}_label").write_text(label + "\n")
            (d / f"temp{i}_input").write_text(f"{milli}\n")

    def test_intel_package_highest_socket(self) -> None:
        self.hwmon(0, "amdgpu", {"edge": 90000})
        self.hwmon(1, "coretemp", {"Package id 0": 36000, "Core 0": 70000})
        self.hwmon(2, "coretemp", {"Package id 1": 48400})
        self.assertEqual(cpu.package_temp(self.sys), 48)

    def test_amd_tdie_before_tctl(self) -> None:
        self.hwmon(0, "k10temp", {"Tctl": 72000, "Tdie": 52000, "Tccd1": 60000})
        self.assertEqual(cpu.package_temp(self.sys), 52)

    def test_amd_tctl_only(self) -> None:
        self.hwmon(0, "k10temp", {"Tctl": 45500, "Tccd1": 50000})
        self.assertEqual(cpu.package_temp(self.sys), 46)

    def test_no_driver(self) -> None:
        self.hwmon(0, "nvme", {"Composite": 40000})
        self.assertIsNone(cpu.package_temp(self.sys))
        self.assertIsNone(cpu.package_temp(self.sys / "missing"))


if __name__ == "__main__":
    unittest.main()
