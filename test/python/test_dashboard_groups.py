"""Tests for the dashboard's own config groups (web/dashboard_groups.py). Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app" / "backend"))

from strata_webui.core.ownership import Owner  # noqa: E402
from strata_webui.strata.model_config import ConfigError  # noqa: E402
from strata_webui.web import dashboard_groups as dg  # noqa: E402

OWNER = Owner(os.getuid(), os.getgid())


class DashboardGroupsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_no_file_means_no_groups(self) -> None:
        self.assertEqual(dg.read(self.dir), [])

    def test_write_and_read_back_in_order(self) -> None:
        groups = [{"name": "Coding", "configs": ["test-coder", "qwen"]}, {"name": "Empty \"one\"", "configs": []}]
        dg.write(self.dir, groups, OWNER)
        path = self.dir / "supervisor-settings" / "dashboard-model-groups.toml"
        self.assertTrue(path.is_file())
        self.assertEqual(dg.read(self.dir), groups)

    def test_names_are_trimmed_and_unique_without_case(self) -> None:
        self.assertEqual(dg.clean([{"name": "  A  ", "configs": []}]), [{"name": "A", "configs": []}])
        with self.assertRaises(ConfigError):
            dg.clean([{"name": "Chat", "configs": []}, {"name": "chat", "configs": []}])
        with self.assertRaises(ConfigError):
            dg.clean([{"name": " ", "configs": []}])
        with self.assertRaises(ConfigError):
            dg.clean([{"name": "x" * 65, "configs": []}])
        with self.assertRaises(ConfigError):
            dg.clean([{"name": "a\nb", "configs": []}])

    def test_a_config_is_in_one_group_only_and_named_right(self) -> None:
        with self.assertRaises(ConfigError):
            dg.clean([{"name": "A", "configs": ["one"]}, {"name": "B", "configs": ["one"]}])
        with self.assertRaises(ConfigError):
            dg.clean([{"name": "A", "configs": ["../etc"]}])
        with self.assertRaises(ConfigError):
            dg.clean({"name": "A"})

    def test_deleted_config_leaves_its_group_and_the_group_stays(self) -> None:
        dg.write(self.dir, [{"name": "A", "configs": ["one"]}, {"name": "B", "configs": ["two", "three"]}], OWNER)
        dg.forget_config(self.dir, "one", OWNER)
        dg.forget_config(self.dir, "three", OWNER)
        self.assertEqual(dg.read(self.dir), [{"name": "A", "configs": []}, {"name": "B", "configs": ["two"]}])

    def test_forget_without_file_writes_nothing(self) -> None:
        dg.forget_config(self.dir, "one", OWNER)
        self.assertFalse((self.dir / "supervisor-settings").exists())

    def test_broken_file_is_an_error_not_an_empty_list(self) -> None:
        path = dg.path_of(self.dir)
        path.parent.mkdir()
        path.write_text("[[group]\nname = ", encoding="utf-8")
        with self.assertRaises(ConfigError):
            dg.read(self.dir)
        dg.forget_config(self.dir, "one", OWNER)   # left as it is
        self.assertEqual(path.read_text(encoding="utf-8"), "[[group]\nname = ")

    def test_model_configs_folder_is_not_touched(self) -> None:
        dg.write(self.dir, [{"name": "A", "configs": []}], OWNER)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["supervisor-settings"])


if __name__ == "__main__":
    unittest.main()
