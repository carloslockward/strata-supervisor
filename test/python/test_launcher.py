"""Tests for the launch control against the fake strata CLI. Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import launcher  # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_strata.py"


def process_alive(pid: int) -> bool:
    """True while pid runs. A zombie counts as gone (state Z in /proc)."""
    try:
        stat_line = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat_line.rsplit(")", 1)[1].split()[0] != "Z"


class LauncherTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state = self.root / "fake-state"
        FAKE.chmod(FAKE.stat().st_mode | stat.S_IXUSR)
        self.env = {"PATH": os.environ.get("PATH", ""), "FAKE_STRATA_STATE": str(self.state)}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def make(self, api_key: str | None = "secret-key-0123456789", **knobs: str) -> launcher.Launcher:
        env = {**self.env, **knobs}
        os.environ.update({k: v for k, v in env.items() if k.startswith("FAKE_")})  # for status/stop calls
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in env if k.startswith("FAKE_")])
        return launcher.Launcher(FAKE, port=8080, data_dir=self.root / "Strata-data", api_key=api_key, env=env,
                                 python_bin=Path(sys.executable), setup_py=FAKE)

    def wait_launch_done(self, ctl: launcher.Launcher, timeout: float = 10) -> None:
        deadline = time.monotonic() + timeout
        while ctl.launch_running() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.3)  # let the follower thread read the status and save the key

    def calls(self) -> list[dict]:
        return [json.loads(line) for line in (self.state / "calls.log").read_text().splitlines()]


class LauncherTest(LauncherTestBase):
    def test_load_then_unload(self) -> None:
        ctl = self.make()
        ctl.start("q2_0-64k", ["--model", "Q2_0", "--context", "64k"])
        self.wait_launch_done(ctl)
        self.assertEqual(ctl.status("q2_0-64k").state, "ready")
        self.assertIn("Strata is serving.", ctl.output())

        launch_call = self.calls()[0]
        self.assertEqual(launch_call["args"][:12], [
            "launch", "--no-tui", "--yes", "--access", "lan", "--port", "8080",
            "--data-dir", str(self.root / "Strata-data"), "--save-preset", "q2_0-64k", "--model"])
        self.assertIn("--api-key-env", launch_call["args"])
        self.assertNotIn("secret-key-0123456789", " ".join(launch_call["args"]))
        self.assertTrue(launch_call["key_env"])

        status = ctl.unload()
        self.assertTrue(status.unloaded)
        self.assertIsNone(ctl.active)

    def test_extra_goes_through_a_preset_file(self) -> None:
        ctl = self.make(XDG_CONFIG_HOME=str(self.root / "config"), FAKE_LAUNCH_SECONDS="1")
        file = self.root / "config" / "strata" / "launch-presets" / f"{launcher.EXTRA_PRESET}.json"
        ctl.start("m1", ["--model", "Q2_0"], extra={"--resident-budget-gib": "20"})
        self.assertEqual(json.loads(file.read_text()), {"extra": {"--resident-budget-gib": "20"}})
        self.wait_launch_done(ctl)
        args = self.calls()[0]["args"]
        self.assertEqual(args[args.index("--preset") + 1], launcher.EXTRA_PRESET)
        self.assertEqual(args[args.index("--save-preset") + 1], "m1")
        self.assertFalse(file.exists())
        self.assertEqual(ctl.plan("m1", [], {"--resident-budget-gib": "20"})[0], 0)
        self.assertIn(launcher.PLAN_PRESET, self.calls()[-1]["args"])
        self.assertEqual(list(file.parent.iterdir()), [])

    def test_extra_that_cannot_be_written_refuses_the_load(self) -> None:
        (self.root / "config").write_text("a file, not a folder")
        ctl = self.make(XDG_CONFIG_HOME=str(self.root / "config"))
        with self.assertRaisesRegex(launcher.LaunchError, "resident-budget-gib"):
            ctl.start("m1", [], extra={"--resident-budget-gib": "20"})
        self.assertIsNone(ctl.active)

    def test_no_key_given(self) -> None:
        ctl = self.make(api_key=None)
        ctl.start("m1", [])
        self.wait_launch_done(ctl)
        launch_call = self.calls()[0]
        self.assertNotIn("--api-key-env", launch_call["args"])
        self.assertFalse(launch_call["key_env"])

    def test_second_load_refused_while_loaded(self) -> None:
        ctl = self.make()
        ran = []
        ctl.start("m1", [], before=lambda: ran.append("m1"))
        with self.assertRaisesRegex(launcher.LaunchError, "still loading"):
            ctl.start("m1", [], before=lambda: ran.append("refused"))   # its log is in use: must not be rotated
        self.assertEqual(ran, ["m1"])
        with self.assertRaisesRegex(launcher.LaunchError, "still loading"):
            ctl.start("m2", [])
        self.wait_launch_done(ctl)
        with self.assertRaisesRegex(launcher.LaunchError, "m1 is ready"):
            ctl.start("m2", [])
        ctl.unload()
        ctl.start("m2", [])
        self.wait_launch_done(ctl)
        self.assertEqual(ctl.active, "m2")

    def test_failed_launch_blocks_switch_until_unloaded(self) -> None:
        ctl = self.make(FAKE_LAUNCH_RESULT="failed")
        ctl.start("m1", [])
        self.wait_launch_done(ctl)
        with self.assertRaisesRegex(launcher.LaunchError, "m1 is failed"):
            ctl.start("m2", [])
        self.assertTrue(ctl.unload().unloaded)

    def test_refused_launch_keeps_stratas_message(self) -> None:
        ctl = self.make(FAKE_LAUNCH_RESULT="refused")
        ctl.start("m1", [])
        self.wait_launch_done(ctl)
        self.assertEqual(ctl.launch_error("m1"), "There is no model called 'UD-IQ1_S'. Did you mean 'UD-IQ1_M'?")
        self.assertIsNone(ctl.launch_error("m2"))

    def test_successful_or_cancelled_launch_has_no_error(self) -> None:
        ctl = self.make()
        ctl.start("m1", [])
        self.wait_launch_done(ctl)
        self.assertIsNone(ctl.launch_error("m1"))
        ctl.unload()
        slow = self.make(FAKE_LAUNCH_SECONDS="5")
        slow.start("m2", [])
        time.sleep(0.3)
        slow.unload()   # cancels with SIGINT: exit 130, but no error
        self.assertIsNone(slow.launch_error("m2"))

    def test_install_runs_stratas_setup_for_one_build(self) -> None:
        ctl = self.make()
        ctl.install("inkling-2-mini/Inkling-2-Mini-Vision.strata", "inkling-2-mini", "UD-IQ1_S", True)
        deadline = time.monotonic() + 10
        while ctl.install_running() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.3)
        state = ctl.install_state()
        self.assertFalse(state["running"])
        self.assertEqual(state["exit_code"], 0)
        self.assertIsNone(state["error"])
        self.assertIn("Setup finished.", state["lines"])
        call = next(c for c in self.calls() if "--no-start" in c["args"])
        self.assertEqual(call["args"][:8], ["--yes", "--no-start", "--family", "inkling-2-mini", "--model", "UD-IQ1_S", "--vision", "yes"])
        self.assertEqual(call["args"][8:], ["--data-dir", str(self.root / "Strata-data")])
        self.assertFalse(call["key_env"])

    def test_install_failure_and_refusals(self) -> None:
        ctl = self.make(FAKE_INSTALL_RESULT="failed")
        ctl.install("x/a", "inkling-2-mini", "SQ-20", False)
        with self.assertRaisesRegex(launcher.LaunchError, "already"):
            ctl.install("x/a", "inkling-2-mini", "SQ-20", False)
        while ctl.install_running():
            time.sleep(0.02)
        time.sleep(0.3)
        self.assertEqual(ctl.install_state()["error"], "The download did not check out.")
        ctl.start("m1", [])
        with self.assertRaisesRegex(launcher.LaunchError, "loading or unloading"):
            ctl.install("x/a", "inkling-2-mini", "SQ-20", False)

    def test_install_beside_a_loaded_model(self) -> None:
        ctl = self.make()
        ctl.start("m1", [])
        while ctl.launch_running():
            time.sleep(0.02)

        def refuse() -> None:
            raise launcher.LaunchError("m1 uses it")
        with self.assertRaisesRegex(launcher.LaunchError, "m1 uses it"):
            ctl.install("x/a", "inkling-2-mini", "SQ-20", False, before=refuse)
        self.assertFalse(ctl.install_running())
        ctl.install("dl", "inkling-2-mini", "SQ-20", False, what="download", flags=["--family", "f", "--model", "m"])
        self.wait_install_done(ctl)
        self.assertEqual(ctl.install_state()["exit_code"], 0)
        self.assertEqual((ctl.active, ctl.status("m1").state), ("m1", "ready"))
        call = next(c for c in self.calls() if "--no-start" in c["args"])
        self.assertEqual(call["args"][:6], ["--yes", "--no-start", "--family", "f", "--model", "m"])

    def test_cancel_install_is_no_error(self) -> None:
        ctl = self.make(FAKE_INSTALL_SECONDS="30")
        ctl.install("x/a", "inkling-2-mini", "SQ-20", False)
        time.sleep(0.3)
        started = time.monotonic()
        ctl.cancel_install()
        self.wait_install_done(ctl)
        self.assertLess(time.monotonic() - started, 5)
        state = ctl.install_state()
        self.assertEqual((state["running"], state["cancelled"], state["error"]), (False, True, None))

    def wait_install_done(self, ctl: launcher.Launcher) -> None:
        deadline = time.monotonic() + 10
        while ctl.install_running() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.3)

    def test_tier_update_runs_strata_models_update(self) -> None:
        ctl = self.make()
        ctl.tier_update("qwen4-35b-a3b/Qwen4-35B-A3B-Compact.strata", "qwen4-35b-a3b", "Compact")
        with self.assertRaisesRegex(launcher.LaunchError, "already"):
            ctl.install("x/a", "inkling-2-mini", "SQ-20", False)
        self.wait_install_done(ctl)
        state = ctl.install_state()
        self.assertEqual((state["exit_code"], state["error"], state["what"]), (0, None, "tier"))
        self.assertIn("Updating the Qwen4 engine to 0.1.79", state["lines"])
        self.assertIn("Updating to the v3 file… 15.26 of 15.26 GB", state["lines"])
        self.assertEqual(state["progress"], {"label": "Updating to the v3 file", "done": 15_262_613_504, "total": 15_262_613_504})
        call = next(c for c in self.calls() if c["args"][:2] == ["models", "update"])
        self.assertEqual(call["args"], ["models", "update", "Compact", "--output", "jsonl"])
        self.assertFalse(call["key_env"])

    def test_tier_update_failure_is_stratas_note(self) -> None:
        ctl = self.make(FAKE_TIER_RESULT="failed")
        ctl.tier_update("x/a", "qwen4-35b-a3b", "Balanced")
        self.wait_install_done(ctl)
        state = ctl.install_state()
        self.assertEqual(state["error"], "There is not enough free space for the v3 file.")
        self.assertEqual(state["exit_code"], 1)   # the command itself ends with 0
        ctl.start("m1", [])
        with self.assertRaisesRegex(launcher.LaunchError, "loading or unloading"):
            ctl.tier_update("x/a", "qwen4-35b-a3b", "Balanced")

    def test_setup_progress(self) -> None:
        lines = ["Downloading ...", "  Inkling-2-Mini-Vision-v2.strata:   0.31 / 0.64 GB (48%)   ", "x"]
        self.assertEqual(launcher.setup_progress(lines),
                         {"label": "Inkling-2-Mini-Vision-v2.strata", "done": 310_000_000, "total": 640_000_000})
        self.assertEqual(launcher.setup_progress(["  checking dflash2.safetensors:   0.10 / 0.55 GB (18%)"])["label"],
                         "checking dflash2.safetensors")
        self.assertIsNone(launcher.setup_progress(["Setup finished."]))

    def test_failure_message(self) -> None:
        self.assertEqual(launcher.failure_message(["x", "strata: first", "y", "strata: The engine stopped."], 6), "The engine stopped.")
        self.assertIn("exit code 3", launcher.failure_message(["no line of Strata's"], 3))
        self.assertEqual(launcher.failure_message(["  [X]  No space left."], 1, "Strata's setup"), "No space left.")

    def test_stop_that_does_nothing_is_detected(self) -> None:
        ctl = self.make(FAKE_STOP_FAILS="1")
        ctl.start("m1", [])
        self.wait_launch_done(ctl)
        original = launcher.UNLOAD_SETTLE_S
        launcher.UNLOAD_SETTLE_S = 0.5
        try:
            status = ctl.unload()
        finally:
            launcher.UNLOAD_SETTLE_S = original
        self.assertEqual(status.state, "ready")
        self.assertEqual(ctl.active, "m1")

    def test_cancel_during_download(self) -> None:
        ctl = self.make(FAKE_LAUNCH_SECONDS="30")
        ctl.start("m1", [])
        time.sleep(0.5)
        started = time.monotonic()
        status = ctl.unload()
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(status.unloaded)
        self.wait_launch_done(ctl)
        self.assertTrue(any("Cancelled" in line for line in ctl.output()))

    def fake_setup(self, body: str) -> Path:
        path = self.root / "setup.py"
        path.write_text("import json, os, signal, sys, time\n" + body)
        return path

    def test_setup_runs_before_the_launch(self) -> None:
        ctl = self.make()
        seen = self.root / "setup.json"
        ctl._setup_py = self.fake_setup(
            f"json.dump([sys.argv[1:], os.getcwd(), sorted(os.environ)], open({str(seen)!r}, 'w'))\n"
            "for i in range(500): print(f'\\r  shard 1: {i / 10:.2f} / 50.00 GB ({i // 5}%)', end='')\nprint()\n")
        ctl.start("m1", ["--model", "X"], setup_flags=["--family", "hy4-flash", "--model", "X"])
        self.wait_launch_done(ctl)
        args, cwd, env = json.loads(seen.read_text())
        self.assertEqual(args, ["--yes", "--no-start", "--family", "hy4-flash", "--model", "X",
                                "--data-dir", str(self.root / "Strata-data")])
        self.assertEqual(cwd, str(self.root))
        self.assertIn("STRATA_CONTROL_INSTALL", env)
        self.assertNotIn("STRATA_LAUNCH_KEY", env)              # the key is for the launch only
        self.assertTrue(self.calls()[0]["key_env"])
        self.assertEqual(ctl.status("m1").state, "ready")
        self.assertEqual(sum("shard 1:" in line for line in ctl.output()), 1)   # one progress line, the last
        self.assertIn("49.90 / 50.00 GB", "\n".join(ctl.output()))

    def test_no_launch_after_a_failed_setup(self) -> None:
        ctl = self.make()
        ctl._setup_py = self.fake_setup("print('[X] not enough free disk space'); sys.exit(1)\n")
        ctl.start("m1", [], setup_flags=[])
        self.wait_launch_done(ctl)
        self.assertEqual(ctl.launch_error("m1"), "not enough free disk space")
        self.assertFalse((self.state / "calls.log").exists() and any(c["args"][:1] == ["launch"] for c in self.calls()))

    def test_cancel_during_the_setup(self) -> None:
        ctl = self.make()
        mark = self.root / "cancelled"
        ctl._setup_py = self.fake_setup(
            "try:\n    print('downloading', flush=True); time.sleep(30)\n"
            f"except KeyboardInterrupt:\n    open({str(mark)!r}, 'w').close(); sys.exit(130)\n")
        ctl.start("m1", [], setup_flags=[])
        time.sleep(0.7)
        started = time.monotonic()
        self.assertTrue(ctl.unload().unloaded)
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(mark.exists())                          # setup ended itself, it was not killed
        self.assertFalse(any(c["args"][:1] == ["launch"] and "--stop" not in c["args"] for c in self.calls()))

    def test_cancel_also_ends_the_download_child(self) -> None:
        pid_file = self.root / "child.pid"
        ctl = self.make(FAKE_LAUNCH_SECONDS="30", FAKE_CHILD_PID_FILE=str(pid_file))
        ctl.start("m1", [])
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        child = int(pid_file.read_text())
        self.assertTrue(ctl.unload().unloaded)
        deadline = time.monotonic() + 3
        while process_alive(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(process_alive(child))

    def test_leftover_child_is_ended_after_the_launch_exited(self) -> None:
        pid_file = self.root / "child.pid"
        ctl = self.make(FAKE_LAUNCH_SECONDS="0.3", FAKE_CHILD_PID_FILE=str(pid_file))
        ctl.start("m1", [])
        self.wait_launch_done(ctl)  # the launch is gone, its child sleeps on
        child = int(pid_file.read_text())
        self.assertTrue(process_alive(child))
        ctl.unload()
        deadline = time.monotonic() + 3
        while process_alive(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(process_alive(child))

    def test_shutdown_within_budget_when_launch_ignores_signals(self) -> None:
        ctl = self.make(FAKE_LAUNCH_SECONDS="60", FAKE_IGNORE_SIGNALS="1", FAKE_STOP_SECONDS="30")
        ctl.start("m1", [])
        time.sleep(0.5)
        started = time.monotonic()
        ctl.shutdown()
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 9.5)
        self.assertFalse(ctl.launch_running())

    def test_shutdown_when_serving(self) -> None:
        ctl = self.make()
        ctl.start("m1", [])
        self.wait_launch_done(ctl)
        started = time.monotonic()
        ctl.shutdown()
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(ctl.status("m1").state, "stopped")

    def test_bad_names(self) -> None:
        for name in ("", "Q2_0", "1model", "a--b", "a b", "../x", "a-", "x" * 49):
            with self.assertRaises(launcher.LaunchError, msg=name):
                launcher.check_model_name(name)
        for name in ("q2_0", "iq3_s-512k", "a_b-c", "x" * 48):
            self.assertEqual(launcher.check_model_name(name), name)


class FakePlaceholder:
    def __init__(self) -> None:
        self.held = True
        self.events: list[str] = []

    def try_hold(self) -> bool:
        self.events.append("try_hold")
        self.held = True
        return True

    def hold(self) -> bool:
        self.events.append("hold")
        self.held = True
        return True

    def release(self) -> None:
        self.events.append("release")
        self.held = False


class LauncherPortTest(LauncherTestBase):
    def test_port_released_for_launch_and_taken_back_after_unload(self) -> None:
        ph = FakePlaceholder()
        ctl = self.make()
        ctl._placeholder = ph
        ctl.start("m1", [])
        self.assertEqual(ph.events, ["release"])
        ctl.tick()  # launch running: must not bind
        self.assertEqual(ph.events, ["release"])
        self.wait_launch_done(ctl)
        ctl.unload()
        self.assertEqual(ph.events, ["release", "hold"])

    def test_tick_takes_port_after_failed_launch(self) -> None:
        ph = FakePlaceholder()
        ctl = self.make(FAKE_LAUNCH_RESULT="failed")
        ctl._placeholder = ph
        ctl.start("m1", [])
        self.wait_launch_done(ctl)
        ctl.tick()
        self.assertEqual(ph.events, ["release", "try_hold"])
        ctl.tick()  # already held: nothing more
        self.assertEqual(ph.events, ["release", "try_hold"])


class ParseRuntimeStatusTest(unittest.TestCase):
    def test_stopped(self) -> None:
        status = launcher.parse_runtime_status('{"schema_version": 1, "ok": true, "profile": "launch-a", "state": "stopped"}\n')
        self.assertTrue(status.unloaded)

    def test_stale(self) -> None:
        status = launcher.parse_runtime_status(json.dumps(
            {"schema_version": 1, "ok": False, "profile": "launch-a", "state": "stale", "error": "owner_host_lost", "exit_code": 6}))
        self.assertEqual((status.state, status.error), ("stale", "owner_host_lost"))
        self.assertFalse(status.unloaded)

    def test_failed_status_passes_stratas_message(self) -> None:
        # Strata 0.2.29 while an unload ends the engine (exit 3), seen 2026-12-13
        text = json.dumps({"schema_version": 1, "ok": False, "error": {"code": 3, "message":
                           "The helper program that runs this model stopped by itself, or does not answer."}})
        status = launcher.parse_runtime_status(text)
        self.assertEqual((status.state, status.error),
                         ("unknown", "The helper program that runs this model stopped by itself, or does not answer."))
        self.assertFalse(status.unloaded)

    def test_garbage_is_unknown_not_stopped(self) -> None:
        for text in ("", "launch-a: stopped", '{"ok": true}', "[]"):
            status = launcher.parse_runtime_status(text)
            self.assertEqual(status.state, "unknown", text)
            self.assertFalse(status.unloaded)


if __name__ == "__main__":
    unittest.main()
