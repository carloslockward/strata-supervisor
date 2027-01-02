"""The files of Strata the supervisor puts right before a call (strata/state_fixes.py)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import catalog, own_models, state_fixes  # noqa: E402


class HardwareFile(unittest.TestCase):
    def test_gone_before_every_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"STRATA_INSTALL_DIR": tmp}):
            path = Path(tmp) / ".strata-mcp" / "hardware-cache.json"
            path.parent.mkdir()
            seen = []

            def runner(args, timeout_s):
                seen.append(path.exists())
                return 1, ""
            for call in (lambda: catalog.installed_models(Path("strata"), runner), lambda: catalog.model_catalog(Path("py"), Path("strata"), runner),
                         lambda: own_models.identify(Path("strata"), Path(tmp), runner), state_fixes.forget_hardware):
                path.write_text("{}", encoding="utf-8")
                call()
                self.assertFalse(path.exists())
            self.assertEqual(seen, [False] * 3)
            path.parent.rmdir()
            state_fixes.forget_hardware()   # no folder yet


if __name__ == "__main__":
    unittest.main()
