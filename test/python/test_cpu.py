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


if __name__ == "__main__":
    unittest.main()
