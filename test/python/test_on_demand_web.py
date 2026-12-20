"""End to end, with ON_DEMAND on: the web UI port's /v1 and llama.cpp-style routes, the real launcher and scheduler, and
fake_strata.py standing in for `strata`, including its HTTP server (FAKE_SERVE=1).

Run from the repo root: python3 -m unittest discover -s test/python
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.core.ownership import Owner  # noqa: E402
from strata_webui.host.startup import Report  # noqa: E402
from strata_webui.strata import model_config as mc  # noqa: E402
from strata_webui.strata import scheduler, upstream  # noqa: E402
from strata_webui.strata.launcher import Launcher  # noqa: E402
from strata_webui.strata.placeholder import Placeholder  # noqa: E402
from strata_webui.web import api, server  # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_strata.py"
KEY = "k" * 24
AUTH = {"Authorization": f"Bearer {KEY}"}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class OnDemandWebTest(unittest.TestCase):
    keep_alive_s = 300.0
    idle_unload = True

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = self.root = Path(self._tmp.name)
        os.environ.update(FAKE_STRATA_STATE=str(root / "fake-state"), FAKE_LAUNCH_SECONDS="0.2", FAKE_SERVE="1")
        self.addCleanup(self._reset_env)
        (root / "config" / "models").mkdir(parents=True)
        (root / "own").mkdir()
        for name in ("a", "b"):
            (root / "own" / f"{name}.gguf").write_bytes(b"x")
        self.report = Report(backend="cuda", engine_usable=True, port=free_port(), ui_port=free_port(), api_key=KEY,
                             on_demand=True)
        self.placeholder = Placeholder(self.report.port, host="127.0.0.1")
        self.placeholder.hold()
        self.addCleanup(self.placeholder.release)
        self.launcher = Launcher(FAKE, port=self.report.port, data_dir=root / "Strata-data", api_key=KEY,
                                 placeholder=self.placeholder)
        owner = Owner(os.getuid(), os.getgid())
        self.store = mc.ConfigStore(root / "config" / "models", owner, (root,))
        for name in ("a", "b"):
            self.save_own(name)
        self.od = scheduler.OnDemand(
            self.launcher,
            flags_for=lambda name: mc.to_flags(self.store.load(name)),
            fetch_activity=lambda: upstream.get_json(self.report.port, KEY, "/v1/status", timeout_s=2.0),
            keep_alive_s=self.keep_alive_s,
            idle_unload=self.idle_unload,
            load_timeout_s=60,
            poll_s=0.05,
            say=lambda message: None,
        )
        self.od.start()
        app = api.AppState(
            report=self.report, launcher=self.launcher, placeholder=self.placeholder, store=self.store,
            gpu_source=None, strata_bin=FAKE, python_bin=Path(sys.executable), engine_log_dir=root / "logs",
            config_dir=root / "config", owner=owner, on_demand=self.od,
        )
        self.app = app
        self.server = server.make_server(app, self.report.ui_port, host="127.0.0.1", api_port=self.report.port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self._stop_everything)

    def _reset_env(self) -> None:
        for key in ("FAKE_STRATA_STATE", "FAKE_LAUNCH_SECONDS", "FAKE_SERVE", "FAKE_LAUNCH_RESULT"):
            os.environ.pop(key, None)

    def _stop_everything(self) -> None:
        self.od.shutdown()
        self.launcher.shutdown(budget_s=8.0)
        for pid_file in (self.root / "fake-state").glob("serve-*.pid"):
            try:
                os.kill(int(pid_file.read_text()), 15)
            except (OSError, ValueError):
                pass

    def save_own(self, name: str) -> None:
        self.store.save(name, mc.from_dict({"model_path": str(self.root / "own" / f"{name}.gguf")}, (self.root,)))

    # ---- helpers

    def request(self, method: str, path: str, body: object = None, headers: dict | None = None) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.report.ui_port, timeout=60)
        raw = None
        all_headers = dict(headers or {})
        if body is not None:
            raw = json.dumps(body).encode()
            all_headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=raw, headers=all_headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def call(self, method: str, path: str, body: object = None, headers: dict | None = None) -> tuple[int, object]:
        status, data = self.request(method, path, body, headers)
        try:
            return status, json.loads(data)
        except ValueError:
            return status, data

    def chat(self, model: str, **extra) -> tuple[int, object]:
        body = {"model": model, "messages": [{"role": "user", "content": "hi"}], **extra}
        return self.call("POST", "/v1/chat/completions", body, AUTH)

    def listing(self) -> dict:
        status, data = self.call("GET", "/v1/models", headers=AUTH)
        self.assertEqual(status, 200)
        return {m["id"]: m for m in data["data"]}

    def statuses(self) -> dict:
        return {name: entry["status"]["value"] for name, entry in self.listing().items()}

    def served_log(self, name: str) -> list[dict]:
        path = self.root / "fake-state" / f"served-{name}.log"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def launches(self, name: str) -> int:
        path = self.root / "fake-state" / "calls.log"
        if not path.exists():
            return 0
        count = 0
        for line in path.read_text().splitlines():
            args = json.loads(line)["args"]
            if args[:1] == ["launch"] and "--stop" not in args and args[args.index("--save-preset") + 1] == name:
                count += 1
        return count

    def wait_status(self, name: str, value: str, timeout: float = 15.0) -> None:
        end = time.time() + timeout
        while time.time() < end:
            if self.statuses().get(name) == value:
                return
            time.sleep(0.1)
        self.fail(f"{name} did not become {value}: {self.statuses()}")


class ChatTest(OnDemandWebTest):
    def test_status_reports_the_mode(self) -> None:
        status, data = self.call("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(data["on_demand"]["enabled"])
        self.assertEqual(data["on_demand"]["phase"], "stopped")

    def test_chat_loads_the_model_and_answers(self) -> None:
        status, data = self.chat("a")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["choices"][0]["message"]["content"], "answer from a")
        self.assertEqual(self.served_log("a")[-1]["model"], "served-a", "Strata gets its own id")
        self.assertEqual(self.statuses(), {"a": "loaded", "b": "unloaded"})

    def test_streamed_answer_arrives_whole(self) -> None:
        status, data = self.request("POST", "/v1/chat/completions",
                                    {"model": "a", "stream": True, "messages": []}, AUTH)
        self.assertEqual(status, 200)
        self.assertIn(b"data: one", data)
        self.assertIn(b"data: two", data)

    def test_concurrent_requests_share_one_load(self) -> None:
        results: list[int] = []
        threads = [threading.Thread(target=lambda: results.append(self.chat("a")[0])) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(results, [200, 200, 200])
        self.assertEqual(self.launches("a"), 1)

    def test_model_list_shows_loaded_and_unloaded(self) -> None:
        self.assertEqual(self.statuses(), {"a": "unloaded", "b": "unloaded"})
        self.chat("a")
        entries = self.listing()
        self.assertEqual(entries["a"]["status"], {"value": "loaded"})
        self.assertEqual(entries["a"]["served_as"], "served-a")
        self.assertEqual(entries["a"]["context_length"], 4096)
        self.assertIsNotNone(entries["a"]["expires_at"])
        status, legacy = self.call("GET", "/models", headers=AUTH)
        self.assertEqual(status, 200)
        self.assertEqual({m["id"]: m["status"]["value"] for m in legacy["data"]}["a"], "loaded")

    def test_switching_models_unloads_the_other(self) -> None:
        self.chat("a")
        status, data = self.chat("b")
        self.assertEqual(status, 200)
        self.assertEqual(data["choices"][0]["message"]["content"], "answer from b")
        self.assertEqual(self.statuses(), {"a": "unloaded", "b": "loaded"})

    def test_keep_alive_in_the_request_sets_the_idle_time(self) -> None:
        status, _ = self.chat("a", keep_alive="1s")
        self.assertEqual(status, 200)
        self.assertFalse(self.served_log("a")[-1]["keep_alive"], "keep_alive is not passed on to Strata")
        self.wait_status("a", "unloaded")

    def test_bad_keep_alive_is_refused_before_anything_loads(self) -> None:
        status, data = self.chat("a", keep_alive="five minutes")
        self.assertEqual(status, 400)
        self.assertEqual(self.launches("a"), 0)

    def test_passthrough_name_goes_to_the_loaded_model(self) -> None:
        self.chat("a")
        status, data = self.chat("gpt-anything")
        self.assertEqual(status, 200)
        self.assertEqual(data["choices"][0]["message"]["content"], "answer from a")
        self.assertEqual(self.served_log("a")[-1]["model"], "gpt-anything")

    def test_unknown_name_is_refused_when_nothing_is_loaded(self) -> None:
        status, data = self.chat("nope")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "model_not_found")
        self.assertIn("a, b", data["error"]["message"])

    def test_unauthorized_requests_load_nothing(self) -> None:
        self.assertEqual(self.call("POST", "/v1/chat/completions", {"model": "a", "messages": []})[0], 401)
        self.assertEqual(self.call("GET", "/v1/models")[0], 401)
        self.assertEqual(self.call("POST", "/models/load", {"model": "a"})[0], 401)
        self.assertEqual(self.launches("a"), 0)
        self.assertEqual(self.statuses(), {"a": "unloaded", "b": "unloaded"})

    def test_failed_launch_answers_502_and_a_retry_works(self) -> None:
        # The launcher copies the environment when it is built: the launch's environment is changed there.
        self.launcher._env["FAKE_LAUNCH_RESULT"] = "failed"
        status, data = self.chat("a")
        self.assertEqual(status, 502)
        self.assertEqual(data["error"]["code"], "model_load_failed")
        self.assertEqual(self.listing()["a"]["status"], {"value": "unloaded", "failed": True})
        self.launcher._env.pop("FAKE_LAUNCH_RESULT")
        status, data = self.chat("a")
        self.assertEqual(status, 200, data)
        self.assertEqual(self.listing()["a"]["status"], {"value": "loaded"})

    def test_model_without_files_is_refused(self) -> None:
        gone = self.root / "own" / "c.gguf"
        gone.write_bytes(b"x")
        self.store.save("c", mc.from_dict({"model_path": str(gone)}, (self.root,)))
        gone.unlink()
        status, data = self.call("POST", "/models/load", {"model": "c"}, AUTH)
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "model_not_downloaded")
        self.assertEqual(self.launches("c"), 0)

    def test_a_model_loaded_in_the_web_ui_serves_the_api(self) -> None:
        status, _ = self.call("POST", "/api/models/a/load", {})
        self.assertEqual(status, 202)
        self.wait_status("a", "loaded")
        status, data = self.chat("a")
        self.assertEqual(status, 200, data)
        self.assertEqual(self.launches("a"), 1)


class LoadRoutesTest(OnDemandWebTest):
    def test_load_and_unload_routes(self) -> None:
        self.assertEqual(self.call("POST", "/models/load?wait=1", {"model": "a"}, AUTH)[0], 200)
        self.assertEqual(self.statuses(), {"a": "loaded", "b": "unloaded"})
        self.assertEqual(self.call("POST", "/models/unload?wait=1", {"model": "a"}, AUTH)[0], 200)
        self.assertEqual(self.statuses(), {"a": "unloaded", "b": "unloaded"})

    def test_unload_of_a_model_that_is_not_loaded_succeeds(self) -> None:
        status, data = self.call("POST", "/models/unload", {"model": "b"}, AUTH)
        self.assertEqual((status, data), (200, {"success": True}))

    def test_load_names_must_be_configured(self) -> None:
        status, data = self.call("POST", "/models/load", {"model": "zzz"}, AUTH)
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "model_not_found")

    def test_name_matches_without_regard_to_case(self) -> None:
        self.assertEqual(self.call("POST", "/models/load?wait=1", {"model": "A"}, AUTH)[0], 200)
        self.assertEqual(self.statuses()["a"], "loaded")

    def test_download_through_the_api_is_refused(self) -> None:
        status, data = self.call("POST", "/models", {"model": "a"}, AUTH)
        self.assertEqual(status, 501)
        self.assertIn("web UI", data["error"]["message"])

    def test_retrieve_one_model(self) -> None:
        status, data = self.call("GET", "/v1/models/b", headers=AUTH)
        self.assertEqual((status, data["id"]), (200, "b"))
        self.assertEqual(self.call("GET", "/v1/models/zzz", headers=AUTH)[0], 404)


class IdleUnloadOffTest(OnDemandWebTest):
    keep_alive_s = 1.0
    idle_unload = False

    def test_loaded_model_stays_when_idle_unload_is_off(self) -> None:
        self.chat("a")
        time.sleep(3)
        self.assertEqual(self.statuses()["a"], "loaded")
        self.assertIsNone(self.od.state()["expires_at"])
        self.assertEqual(self.call("POST", "/models/unload?wait=1", {"model": "a"}, AUTH)[0], 200)
        self.assertEqual(self.statuses()["a"], "unloaded")


class IdleUnloadOnTest(OnDemandWebTest):
    keep_alive_s = 1.0

    def test_model_unloads_after_keep_alive_and_loads_again(self) -> None:
        self.chat("a")
        self.assertEqual(self.statuses()["a"], "loaded")
        self.wait_status("a", "unloaded")
        status, data = self.chat("a")
        self.assertEqual(status, 200)
        self.assertEqual(self.launches("a"), 2)


if __name__ == "__main__":
    unittest.main()
