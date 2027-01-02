"""Tests for the steps from an older version (migrations.py). Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui import migrations  # noqa: E402
from strata_webui.core.ownership import Owner  # noqa: E402
from strata_webui.web import changelog, dashboard_groups  # noqa: E402

OWNER = Owner(os.getuid(), os.getgid())


class MigrationsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.settings = self.dir / "supervisor-settings"

    def test_fresh_install(self) -> None:
        migrations.run(self.dir, OWNER)
        self.assertEqual(list(self.dir.iterdir()), [])
        migrations.run(self.dir / "missing", OWNER)                        # no /config: the start checks say so
        self.assertFalse((self.dir / "missing").exists())

    def test_config_groups(self) -> None:                                  # until 1.2.2
        old = self.settings / "dashboard-model-groups.toml"
        new = dashboard_groups.path_of(self.dir)
        self.settings.mkdir()
        old.write_text('# mine\n[[group]]\nname = "A"\nconfigs = ["one"]\n')
        migrations.run(self.dir, OWNER)
        self.assertFalse(old.exists())
        self.assertTrue(new.read_text().startswith("# mine\n"))
        self.assertEqual(dashboard_groups.read(self.dir), [{"name": "A", "configs": ["one"]}])
        old.write_text("")                                                 # both: the new one counts, nothing is lost
        migrations.run(self.dir, OWNER)
        self.assertTrue(old.exists())
        self.assertEqual(len(dashboard_groups.read(self.dir)), 1)

    def test_last_seen_version(self) -> None:                              # until 1.2.2
        old = self.dir / "last-seen-version"
        old.write_text("1.2.2\n")
        migrations.run(self.dir, OWNER)
        self.assertFalse(old.exists())
        self.assertEqual(changelog.read_seen(self.dir), "1.2.2")
        changelog.write_seen(self.dir, "1.3.0", OWNER)
        old.write_text("1.2.2\n")                                          # back on an older version, and forward again
        migrations.run(self.dir, OWNER)
        self.assertFalse(old.exists())
        self.assertEqual(changelog.read_seen(self.dir), "1.3.0")

    def test_one_that_fails_does_not_stop_the_others(self) -> None:
        self.settings.mkdir()
        (self.settings / "dashboard-model-groups.toml").write_text("")
        (self.dir / "last-seen-version").write_text("1.2.2\n")
        rename = os.rename
        with mock.patch.object(migrations.os, "rename", side_effect=lambda a, b: rename(a, b) if "last-seen" in str(a) else self.fail_io()):
            migrations.run(self.dir, OWNER)
        self.assertEqual(changelog.read_seen(self.dir), "1.2.2")
        self.assertTrue((self.settings / "dashboard-model-groups.toml").exists())

    def fail_io(self) -> None:
        raise OSError("read-only")


if __name__ == "__main__":
    unittest.main()
