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
# Strata's line, from Hy4.0 (settings.py, 0.2.43 to 0.2.45)
LINE = "[!] Hy4-Flash answers one request at a time, so --parallel 2 is not used."
OURS = launch_notes.HY41_LINES[0][1]


class LaunchNotesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.models = self.root / "Strata-data" / "models"

    def test_hy41_warnings_from_the_older_model(self) -> None:
        for line in ("[!] Hy4-Flash answers one request at a time, so --parallel 2 is not used.",
                     "[!] 256K is more than Hy4-Flash is set up for (128K)."):
            self.assertIn("older Hy4.0", launch_notes.explain(line, "hy4-flash"))
            self.assertIn("does take the thinking effort", launch_notes.explain(
                "[!] --effort is for Qwen4-35B-A3B only and is not used with this model.", "hy4-flash"))
            self.assertIsNone(launch_notes.explain(line, "ling-3.2-air"))
        self.assertIsNone(launch_notes.explain("Strata is serving.", "hy4-flash"))

    def test_qwen4_amd_memory_error(self) -> None:
        error = ("The engine stopped while it was loading the model (exit code 1): strata: HIP virtual memory: hipMemCreate failed: "
                 "out of memory. The card or memory ran out.")
        self.assertIn("Growing context cache", launch_notes.explain(error, "qwen4-35b-a3b"))
        self.assertIn("Growing context cache", launch_notes.explain(error, "qwen4-35b-a3b", "on"))
        self.assertIsNone(launch_notes.explain(error, "qwen4-35b-a3b", "off"))      # done already: no advice
        self.assertIsNone(launch_notes.explain(error, "nemochonk"))
        self.assertIsNone(launch_notes.explain("CUDA out of memory. The card or memory ran out.", "qwen4-35b-a3b"))

    def test_note_goes_with_the_launch_error(self) -> None:
        error = "HIP virtual memory: hipMemCreate failed: out of memory."
        launcher = Launcher(FAKE, port=1, data_dir=self.root / "Strata-data", api_key="k" * 24)
        ended = mock.Mock(poll=lambda: 6)
        launcher._launch = mock.Mock(process=ended, error=error, explain=lambda line: launch_notes.explain(line, "qwen4-35b-a3b"))
        launcher._launch.name = "q4"
        self.assertEqual(launcher.launch_note("q4"), launch_notes.HIP_GROW_NOTE)
        self.assertIsNone(launcher.launch_note("other"))
        launcher._launch.error = None
        self.assertIsNone(launcher.launch_note("q4"))

    def test_load_puts_it_below_stratas_line_and_logs_it_once(self) -> None:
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
            (self.root / "config" / "hy.toml").write_text('model = "IQ2_CH"\nfamily = "hy4-flash"\nparallel = 2\nmodel_path = "%s"\n' % self.models)
            for _ in range(2):   # a second load logs it again
                app.load("hy")
                deadline = time.monotonic() + 10
                while not any("ended with exit code" in line for line in launcher.output("hy")) and time.monotonic() < deadline:
                    time.sleep(0.02)
                out = launcher.output("hy")
                at = [i for i, line in enumerate(out) if line == LINE]
                self.assertEqual(len(at), 2)
                for i in at:
                    self.assertEqual(out[i + 1], f"Strata Supervisor info: {OURS}")
                launcher.unload()
            self.assertEqual(sum(OURS in str(c) for c in log.call_args_list), 2)

    def test_dropped_setting_is_shown_until_the_unload(self) -> None:
        said = "This engine does not list --exprt-vram, so --set exprt-vram was dropped and the launch continues without it."
        env = {"FAKE_STRATA_STATE": str(self.root / "fake-state"), "FAKE_LAUNCH_SECONDS": "0.1", "FAKE_LAUNCH_SAYS": f"[!] {said}",
               "SUPERVISOR_STRATA_VERSION": "0.2.47"}
        with mock.patch.dict(os.environ, env):
            (self.root / "config").mkdir()
            report = Report(backend="cuda", engine_usable=True, port=1, ui_port=2, api_key="k" * 24)
            launcher = Launcher(FAKE, port=1, data_dir=self.root / "Strata-data", api_key=report.api_key)
            app = api.AppState(report=report, launcher=launcher, placeholder=Placeholder(0, host="127.0.0.1"),
                               store=model_config.ConfigStore(self.root / "config", Owner(os.getuid(), os.getgid()), (self.root,)),
                               gpu_source=None, strata_bin=FAKE, python_bin=Path(sys.executable),
                               engine_log_dir=self.root / "logs", strata_models_dir=self.models)
            (self.root / "config" / "m1.toml").write_text('model = "Q2_0"\nextra_set = ["exprt-vram=12"]\n')
            app.load("m1")
            deadline = time.monotonic() + 10
            while launcher.launch_running() and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(0.1)
            shown = app._model_state()["dropped"]
            self.assertEqual(len(shown), 1)   # Strata writes the line twice
            self.assertEqual(shown[0]["strata"], f"Strata info: {said}")
            self.assertIn('field "Engine settings"', shown[0]["note"])
            launcher.unload()
            self.assertEqual(app._model_state()["dropped"], [])
        note = launch_notes.dropped_note(said.replace("exprt-vram", "gpus"), [], "0.2.47")   # one the form sets itself
        self.assertIn("comes from Strata 0.2.47 and not from your settings", note)
        self.assertIsNone(launch_notes.dropped_line("Strata is serving."))


if __name__ == "__main__":
    unittest.main()
