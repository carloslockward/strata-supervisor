"""Tests for the server's disks (host/disks.py). Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.host import disks  # noqa: E402


class DisksTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sys = Path(self._tmp.name) / "sys"
        self.stats = Path(self._tmp.name) / "diskstats"
        self.now = 100.0
        self.load = disks.DiskLoad(self.sys, self.stats, clock=lambda: self.now)

    def disk(self, name: str, folder: str = "pci0", size: int = 1000, **files: str) -> None:
        """A disk as in sysfs: /sys/block/<name> is a link into /sys/devices."""
        real = self.sys / "devices" / folder / "block" / name
        (real / "device").mkdir(parents=True)
        (real / "queue").mkdir()
        (self.sys / "block").mkdir(exist_ok=True)
        (self.sys / "block" / name).symlink_to(real)
        (real / "size").write_text(f"{size}\n")
        for key, text in files.items():
            (real / key.replace("__", "/")).write_text(text + "\n")

    def counters(self, name: str, read: int, written: int, busy_ms: int) -> None:
        self.stats.write_text(f"   8       0 {name} 10 0 {read} 5 20 0 {written} 7 0 {busy_ms} 12 0 0 0 0 0 0\n"
                              f"   8       1 {name}1 1 0 1 1 1 0 1 1 0 1 1\n")

    def test_list(self) -> None:
        self.disk("sda", "pci0/usb4/4-3", device__model="SSD PLUS 1000GB ", device__vendor="SanDisk ", device__wwid="naa.5", queue__rotational="0")
        self.disk("sdb", device__model="WDC WD80", device__vendor="ATA     ", device__wwid="t10.ATA  WDC", queue__rotational="1")
        self.disk("nvme0n1", device__model="Lexar", wwid="eui.1", queue__rotational="0")
        found = {d["device"]: d for d in disks.list_disks(self.sys)}
        self.assertEqual(found["sda"], {"id": "naa.5", "device": "sda", "model": "SanDisk SSD PLUS 1000GB", "size_bytes": 512000, "kind": "SSD (USB)"})
        self.assertEqual((found["sdb"]["model"], found["sdb"]["kind"]), ("WDC WD80", "HDD"))
        self.assertEqual((found["nvme0n1"]["id"], found["nvme0n1"]["kind"]), ("eui.1", "NVMe SSD"))

    def test_left_out(self) -> None:
        self.disk("sr0")
        self.disk("sdc", size=0)                       # a card reader without a card
        self.disk("nvme0c0n1", hidden="1")
        (self.sys / "block" / "loop0").mkdir()         # no `device`: loop, md, dm, zram, zd
        self.assertEqual(disks.list_disks(self.sys), [])
        self.assertEqual(disks.list_disks(self.sys / "nothing"), [])

    def test_same_or_no_wwid_uses_the_name(self) -> None:
        self.disk("sda", device__wwid="naa.0")
        self.disk("sdb", device__wwid="naa.0")
        self.disk("sdc")
        self.assertEqual([d["id"] for d in disks.list_disks(self.sys)], ["sda", "sdb", "sdc"])

    def read(self) -> tuple:
        d = self.load.read(["naa.5"])[0]
        return d["read_bps"], d["write_bps"], d["busy_pct"]

    def test_speed_and_load(self) -> None:
        self.disk("sda", device__wwid="naa.5")
        self.counters("sda", 0, 0, 0)
        self.assertEqual(self.read(), (None, None, None))
        self.now += 2
        self.counters("sda", 2_000_000, 1000, 500)
        self.assertEqual(self.read(), (512_000_000, 256_000, 25.0))
        self.now += 0.1                                # another tab asks at once
        self.counters("sda", 2_000_100, 1000, 510)
        self.assertEqual(self.read(), (512_000_000, 256_000, 25.0))
        self.now += 2
        self.counters("sda", 0, 0, 0)                  # the counters started over
        self.assertEqual(self.read(), (None, None, None))
        self.now += 600                                # nobody looked: no mean over ten minutes
        self.counters("sda", 5000, 0, 5)
        self.assertEqual(self.read(), (None, None, None))

    def test_peak(self) -> None:
        self.disk("sda", device__wwid="naa.5")
        peaks = []
        for read, written in ((0, 0), (100, 0), (100, 1_000_000), (200, 1_000_000)):
            self.counters("sda", read, written, 0)
            peaks.append(self.load.read(["naa.5"])[0]["peak_bps"])
            self.now += 2
        self.assertEqual(peaks, [100_000_000, 100_000_000, 256_000_000, 256_000_000])   # at least 100 MB/s, then the highest

    def test_gone_and_none(self) -> None:
        self.assertEqual(self.load.read(["naa.9"]), [{"id": "naa.9", "found": False}])
        self.assertEqual(self.load.read([]), [])

    def test_no_diskstats(self) -> None:
        self.disk("sda", device__wwid="naa.5")
        self.assertEqual(self.read(), (None, None, None))


if __name__ == "__main__":
    unittest.main()
