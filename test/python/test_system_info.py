"""Tests for the Hardware page's overview (host/system_info.py). Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app" / "backend"))

from strata_webui.host import system_info as si  # noqa: E402

CPUINFO = "".join(
    f"processor\t: {n}\nvendor_id\t: GenuineIntel\nmodel name\t: Intel(R) Core(TM)  i5-14600K\nphysical id\t: 0\ncore id\t\t: {n // 2}\n\n"
    for n in range(8))


class SystemInfoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_cpu_counts_sockets_cores_threads(self) -> None:
        info = si.cpu(self.write("cpuinfo", CPUINFO))
        self.assertEqual(info, {"model": "Intel(R) Core(TM) i5-14600K", "vendor": "GenuineIntel", "sockets": 1, "cores": 4, "threads": 8})

    def test_cpu_unreadable_is_empty_not_an_error(self) -> None:
        self.assertEqual(si.cpu(self.root / "missing")["threads"], None)

    def test_nvidia_details(self) -> None:
        out = si.parse_nvidia_details("0, 620.70.06, 350.00, 8.6\n1, 620.70.06, 180.00, 12.0\n2, 620.70.06, [N/A], [N/A]\n")
        self.assertEqual(out[0], {"vendor": "NVIDIA", "architecture": "Ampere", "driver": "NVIDIA 620.70.06", "power_limit_w": 350})
        self.assertEqual(out[1]["architecture"], "Blackwell")
        self.assertEqual((out[2]["architecture"], out[2]["power_limit_w"]), (None, None))

    def test_nvidia_details_old_driver_without_compute_cap(self) -> None:
        calls = []

        def runner(args, timeout):
            calls.append(args)
            return (2, "Field compute_cap is not a valid field") if "compute_cap" in args[1] else (0, "0, 535.1, 320.00\n")
        out = si.nvidia_details(runner, binary="nvidia-smi")
        self.assertEqual(len(calls), 2)
        self.assertEqual(out[0], {"vendor": "NVIDIA", "architecture": None, "driver": "NVIDIA 535.1", "power_limit_w": 320})

    def test_nvidia_details_without_tool_or_failing(self) -> None:
        self.assertEqual(si.nvidia_details(lambda a, t: (1, "boom"), binary="nvidia-smi"), {})

    def test_amd_details_from_sysfs(self) -> None:
        self.write("sys/class/kfd/kfd/topology/nodes/0/properties", "gfx_target_version 0\nsimd_count 0\n")
        self.write("sys/class/kfd/kfd/topology/nodes/1/properties", "gfx_target_version 110000\nsimd_count 192\ndrm_render_minor 129\n")
        self.write("sys/class/drm/renderD129/device/hwmon/hwmon4/power1_cap", "291000000\n")
        out = si.amd_details(self.root / "sys")
        self.assertEqual(list(out), [0])
        self.assertEqual(out[0]["architecture"], "RDNA 3 (gfx1100)")
        self.assertEqual(out[0]["power_limit_w"], 291)
        self.assertTrue(out[0]["driver"].startswith("amdgpu"))

    def test_amd_details_without_kfd(self) -> None:
        self.assertEqual(si.amd_details(self.root / "nothing"), {})

    def test_system_reads_board_and_os(self) -> None:
        self.write("sys/class/dmi/id/board_vendor", "ASRock\n")
        self.write("sys/class/dmi/id/board_name", "Z790 Pro RS\n")
        self.write("etc/os-release", 'PRETTY_NAME="Ubuntu 24.04.5 LTS"\nNAME="Ubuntu"\n')
        info = si.system(self.root / "sys", self.root / "etc", {"total": 47 * 2**30})
        self.assertEqual((info["board"], info["container_os"], info["memory_bytes"]), ("ASRock Z790 Pro RS", "Ubuntu 24.04.5 LTS", 47 * 2**30))

    def test_system_placeholder_board_and_missing_files(self) -> None:
        self.write("sys/class/dmi/id/board_vendor", "To be filled by O.E.M.\n")
        info = si.system(self.root / "sys", self.root / "etc")
        self.assertEqual((info["board"], info["container_os"], info["memory_bytes"]), (None, None, None))


if __name__ == "__main__":
    unittest.main()
