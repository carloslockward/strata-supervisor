"""The supervisor's own line under a wrong line of `strata launch`. Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.core import messages  # noqa: E402
from strata_webui.host.startup import Report  # noqa: E402
from strata_webui.strata import launch_notes, model_config  # noqa: E402
from strata_webui.strata.launcher import Launcher  # noqa: E402
from strata_webui.core.ownership import Owner  # noqa: E402
from strata_webui.strata.placeholder import Placeholder  # noqa: E402
from strata_webui.web import api  # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_strata.py"
# Strata's line as seen in 0.2.42 (runner.py check_pictures())
LINE = ("[!] Pictures could not be switched on: this engine does not carry the picture reader, or this model cannot read "
        "pictures, so it will answer text only.")


class LaunchNotesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.models = self.root / "Strata-data" / "models"
        (self.models / "deepseek41").mkdir(parents=True)

    def add_reader(self, name: str = "mmproj-DeepSeek-V4.1-Flash-1214-Q8_0.gguf") -> None:
        (self.models / "deepseek41" / name).touch()

    def test_only_deepseek_with_the_reader_on_disk(self) -> None:
        self.assertIsNone(launch_notes.explain(LINE, "deepseek41", self.models))   # no file: Strata is right
        self.add_reader("mmproj-DeepSeek-V4.1-Flash-1214-Q8_0.gguf.part")
        self.assertIsNone(launch_notes.explain(LINE, "deepseek41", self.models))
        self.add_reader()
        self.assertEqual(launch_notes.explain(LINE, "deepseek41", self.models), launch_notes.DSV41_PICTURES)
        self.assertIsNone(launch_notes.explain(LINE, "inkling-2-mini", self.models))
        self.assertIsNone(launch_notes.explain("Strata is serving.", "deepseek41", self.models))
        self.assertIsNone(launch_notes.explain(LINE, "deepseek41", None))

    def test_hy41_warnings_from_the_older_model(self) -> None:
        for line in ("[!] Hy4-Flash answers one request at a time, so --parallel 2 is not used.",
                     "[!] 256K is more than Hy4-Flash is set up for (128K)."):
            self.assertIn("older Hy4.0", launch_notes.explain(line, "hy4-flash", self.models))
            self.assertIsNone(launch_notes.explain(line, "ling-3.2-air", self.models))
        self.assertIsNone(launch_notes.explain("Strata is serving.", "hy4-flash", self.models))

    def test_load_puts_it_below_stratas_line_and_logs_it_once(self) -> None:
        self.add_reader()
        env = {"FAKE_STRATA_STATE": str(self.root / "fake-state"), "FAKE_LAUNCH_SECONDS": "0.1", "FAKE_LAUNCH_SAYS": LINE}
        with mock.patch.dict(os.environ, env), mock.patch.object(messages, "log") as log:
            (self.root / "config").mkdir()
            report = Report(backend="cuda", engine_usable=True, port=1, ui_port=2, api_key="k" * 24)
            placeholder = Placeholder(0, host="127.0.0.1")
            launcher = Launcher(FAKE, port=1, data_dir=self.root / "Strata-data", api_key=report.api_key)
            app = api.AppState(report=report, launcher=launcher, placeholder=placeholder,
                               store=model_config.ConfigStore(self.root / "config", Owner(os.getuid(), os.getgid()), (self.root,)),
                               gpu_source=None, strata_bin=FAKE, python_bin=Path(sys.executable),
                               engine_log_dir=self.root / "logs", strata_models_dir=self.models)
            (self.root / "config" / "ds.toml").write_text('model = "GSQ-RCO-IQ1_S"\nfamily = "deepseek41"\nvision = "on"\n')
            for _ in range(2):   # a second load logs it again
                app.load("ds")
                deadline = time.monotonic() + 10
                while not any("ended with exit code" in line for line in launcher.output("ds")) and time.monotonic() < deadline:
                    time.sleep(0.02)
                out = launcher.output("ds")
                at = [i for i, line in enumerate(out) if line == LINE]
                self.assertEqual(len(at), 2)
                for i in at:
                    self.assertEqual(out[i + 1], f"Strata Supervisor info: {launch_notes.DSV41_PICTURES}")
                launcher.unload()
            self.assertEqual(sum(launch_notes.DSV41_PICTURES in str(c) for c in log.call_args_list), 2)


if __name__ == "__main__":
    unittest.main()
