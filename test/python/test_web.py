"""Tests for the web API against the fake strata CLI. Run: python3 -m unittest discover -s test/python"""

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

from strata_webui.strata import model_config  # noqa: E402
from strata_webui.web import api, server  # noqa: E402
from strata_webui.strata.launcher import Launcher  # noqa: E402
from strata_webui.core.ownership import Owner  # noqa: E402
from strata_webui.strata.placeholder import Placeholder  # noqa: E402
from strata_webui.host.startup import Report  # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_strata.py"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class CachedTest(unittest.TestCase):
    def test_errors_expire_sooner(self) -> None:
        from strata_webui.core import commands
        calls = []
        cache = commands.Cached(lambda: calls.append(1) or {"error": "probe failed"}, ttl_s=600)
        cache.get()
        cache._at -= commands.ERROR_TTL_S + 1  # pretend time passed
        cache.get()
        self.assertEqual(len(calls), 2)
        ok = commands.Cached(lambda: calls.append(1) or {"error": None}, ttl_s=600)
        ok.get()
        ok._at -= commands.ERROR_TTL_S + 1
        ok.get()
        self.assertEqual(len(calls), 3)


    def test_without_expiry(self) -> None:
        # Strata's list has no timer (2026-12-13): computed once, again only after invalidate() or fresh=True
        from strata_webui.core import commands
        calls = []
        cache = commands.Cached(lambda: calls.append(1) or {"error": None}, ttl_s=float("inf"))
        cache.get()
        cache._at -= 10 ** 9
        cache.get()
        self.assertEqual(len(calls), 1)
        cache.invalidate()
        cache.get()
        cache.get(fresh=True)
        self.assertEqual(len(calls), 3)

    def test_readers_do_not_wait_for_a_fresh_read(self) -> None:
        # 2026-12-16: while Strata's list is read fresh (about 0.6 s), the Models page's file list takes the old one at
        # once instead of waiting
        import threading, time
        from strata_webui.core import commands
        gate = threading.Event()
        values = iter(["old", "new"])
        def compute():
            v = next(values)
            if v == "new":
                gate.wait(5)
            return v
        cache = commands.Cached(compute, ttl_s=float("inf"))
        self.assertEqual(cache.get(), "old")
        fresh = []
        t = threading.Thread(target=lambda: fresh.append(cache.get(fresh=True)))
        t.start()
        time.sleep(0.05)                       # the fresh read is running
        t0 = time.monotonic()
        self.assertEqual(cache.get(), "old")   # not blocked
        self.assertLess(time.monotonic() - t0, 0.5)
        gate.set()
        t.join(5)
        self.assertEqual(fresh, ["new"])
        self.assertEqual(cache.get(), "new")

    def test_invalidate_during_a_read_reads_again(self) -> None:
        # a change during a computation (a delete while the list is read): its result is not kept as valid
        import threading, time
        from strata_webui.core import commands
        gate = threading.Event()
        calls = []
        def compute():
            calls.append(1)
            if len(calls) == 1:
                gate.wait(5)
            return len(calls)
        cache = commands.Cached(compute, ttl_s=float("inf"))
        t = threading.Thread(target=cache.get)
        t.start()
        time.sleep(0.05)
        cache.invalidate()
        gate.set()
        t.join(5)
        self.assertEqual(cache.get(), 2)

    def test_fresh_read_takes_only_a_later_one(self) -> None:
        # two fresh requests at once: the second waits, and reads again, since the first began before it asked
        import threading, time
        from strata_webui.core import commands
        gate = threading.Event()
        calls = []
        def compute():
            calls.append(1)
            if len(calls) == 1:
                gate.wait(5)
            return len(calls)
        cache = commands.Cached(compute, ttl_s=float("inf"))
        first = threading.Thread(target=lambda: cache.get(fresh=True))
        first.start()
        time.sleep(0.05)
        second = []
        t = threading.Thread(target=lambda: second.append(cache.get(fresh=True)))
        t.start()
        time.sleep(0.05)
        gate.set()
        first.join(5); t.join(5)
        self.assertEqual(second, [2])


class VersionsTest(unittest.TestCase):
    def test_release_build(self) -> None:
        v = api.versions({"SUPERVISOR_VERSION": "0.1.0", "SUPERVISOR_COMMIT": "f01ec60",
                          "SUPERVISOR_STRATA_VERSION": "0.2.12", "SUPERVISOR_STRATA_FLAVOR": "cuda13"})
        self.assertEqual(v, {"supervisor": "0.1.0", "strata": "0.2.12", "flavor": "cuda13"})

    def test_dev_build_shows_commit(self) -> None:
        v = api.versions({"SUPERVISOR_VERSION": "dev", "SUPERVISOR_COMMIT": "f01ec60", "SUPERVISOR_STRATA_VERSION": "0.2.12"})
        self.assertEqual(v["supervisor"], "dev (f01ec60)")

    def test_local_run_without_build_values(self) -> None:
        self.assertEqual(api.versions({}), {"supervisor": "dev", "strata": "unknown", "flavor": ""})


class MemoryLimitsTest(unittest.TestCase):
    def test_sources(self) -> None:
        from strata_webui.host import memory
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meminfo = root / "meminfo"
            meminfo.write_text("MemTotal: 1048576 kB\nSwapTotal: 2097152 kB\n")
            # no cgroup files at all: both from the host
            self.assertEqual(memory.memory_limits(root, meminfo),
                             {"ram_bytes": 1024**3, "ram_from": "host", "swap_bytes": 2 * 1024**3, "swap_from": "host"})
            (root / "memory.max").write_text("max\n")
            (root / "memory.swap.max").write_text("536870912\n")
            self.assertEqual(memory.memory_limits(root, meminfo),
                             {"ram_bytes": 1024**3, "ram_from": "host", "swap_bytes": 512 * 1024**2, "swap_from": "container"})


class WebTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        os.environ["FAKE_STRATA_STATE"] = str(root / "fake-state")
        os.environ["FAKE_LAUNCH_SECONDS"] = "0.3"
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("FAKE_STRATA_STATE", "FAKE_LAUNCH_SECONDS")])
        (root / "config" / "models").mkdir(parents=True)
        self.report = Report(backend="cuda", engine_usable=True, port=free_port(), ui_port=free_port(), api_key="k" * 24)
        self.placeholder = Placeholder(self.report.port, host="127.0.0.1")
        self.placeholder.hold()
        self.addCleanup(self.placeholder.release)
        launcher = Launcher(FAKE, port=self.report.port, data_dir=root / "Strata-data", api_key=self.report.api_key,
                            placeholder=self.placeholder)
        self.app = api.AppState(
            report=self.report, launcher=launcher, placeholder=self.placeholder,
            store=model_config.ConfigStore(root / "config" / "models", Owner(os.getuid(), os.getgid()), (root,)),
            gpu_source=None, strata_bin=FAKE, python_bin=Path(sys.executable), engine_log_dir=root / "logs",
        )
        self.server = server.make_server(self.app, self.report.ui_port, host="127.0.0.1")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self._tmp.cleanup)

    def call(self, method: str, path: str, body: object = None, headers: dict | None = None) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.report.ui_port, timeout=10)
        all_headers = {"Content-Type": "application/json"} if body is not None else {}
        all_headers.update(headers or {})
        raw = json.dumps(body).encode() if body is not None and not isinstance(body, bytes) else body
        try:
            conn.request(method, path, body=raw, headers=all_headers)
            response = conn.getresponse()
            data = response.read()
            return response.status, json.loads(data) if data and response.getheader("Content-Type", "").startswith("application/json") else {}
        finally:
            conn.close()

    def test_page_and_health(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.report.ui_port, timeout=5)
        conn.request("GET", "/")
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))
        self.assertIn("img-src 'self' data:", response.getheader("Content-Security-Policy"))
        self.assertIn(b"<title>Strata Supervisor</title>", response.read())
        conn.close()
        self.assertEqual(self.call("GET", "/api/health"), (200, {"ok": True}))
        self.assertEqual(self.call("GET", "/nope")[0], 404)
        conn = http.client.HTTPConnection("127.0.0.1", self.report.ui_port, timeout=5)
        conn.request("GET", "/logo.svg")
        response = conn.getresponse()
        self.assertEqual((response.status, response.getheader("Content-Type")), (200, "image/svg+xml"))
        self.assertIn(b"<svg", response.read())
        conn.close()

    def test_page_modules(self) -> None:
        """The page's modules come from app/frontend/js and nowhere else."""
        def get(path: str) -> tuple[int, str, bytes]:
            conn = http.client.HTTPConnection("127.0.0.1", self.report.ui_port, timeout=5)
            try:
                conn.request("GET", path)
                response = conn.getresponse()
                return response.status, response.getheader("Content-Type", ""), response.read()
            finally:
                conn.close()
        status, kind, body = get("/js/main.js")
        self.assertEqual((status, kind), (200, "text/javascript; charset=utf-8"))
        self.assertIn(b"import", body)
        self.assertEqual(get("/js/pages/dashboard.js")[0], 200)
        for path in ("/js/missing.js", "/js/../index.html", "/js/%2e%2e/index.html", "/js/../../backend/strata_webui/web/server.py",
                     "/js/.hidden.js", "/js/Main.js", "/js/main.css", "/js/pages", "/app.js"):
            self.assertEqual(get(path)[0], 404, path)

    def test_changelog_route_and_seen(self) -> None:
        root = Path(self._tmp.name)
        (root / "CHANGELOG.md").write_text("# Changelog\n\n## [v1.0.5] - 2026-11-23\n\n- New.\n\n## [v1.0.4] - 2026-11-22\n\n- Old.\n")
        self.app.changelog_path = root / "CHANGELOG.md"
        self.app.config_dir = root / "config"
        self.app.owner = Owner(os.getuid(), os.getgid())
        os.environ["SUPERVISOR_VERSION"] = "1.0.5"
        self.addCleanup(os.environ.pop, "SUPERVISOR_VERSION", None)
        status, data = self.call("GET", "/api/changelog")
        self.assertEqual(status, 200)
        self.assertEqual((data["current"], data["unseen"]), ("1.0.5", ["1.0.5"]))
        self.assertEqual([e["version"] for e in data["entries"]], ["1.0.5", "1.0.4"])
        origin = {"Origin": f"http://127.0.0.1:{self.report.ui_port}"}
        self.assertEqual(self.call("POST", "/api/changelog/seen", {}, origin), (200, {"seen": "1.0.5"}))
        self.assertEqual((root / "config" / "last-seen-version").read_text(), "1.0.5\n")
        self.assertEqual(self.call("GET", "/api/changelog")[1]["unseen"], [])
        self.assertEqual(self.call("POST", "/api/changelog/seen", {}, {"Origin": "http://evil.example"})[0], 403)

    def test_dashboard_groups_route(self) -> None:
        root = Path(self._tmp.name)
        self.app.config_dir = root / "config"
        (root / "config").mkdir(exist_ok=True)
        self.app.owner = Owner(os.getuid(), os.getgid())
        self.assertEqual(self.call("GET", "/api/dashboard-groups"), (200, {"groups": [], "error": None}))
        origin = {"Origin": f"http://127.0.0.1:{self.report.ui_port}"}
        groups = [{"name": "Coding", "configs": ["m1"]}, {"name": "Empty", "configs": []}]
        self.assertEqual(self.call("POST", "/api/dashboard-groups", {"groups": groups}, origin), (200, {"groups": groups}))
        self.assertEqual(self.call("GET", "/api/dashboard-groups")[1]["groups"], groups)
        self.assertTrue((root / "config" / "supervisor-settings" / "dashboard-model-groups.toml").is_file())
        self.assertEqual(self.call("POST", "/api/dashboard-groups", {"groups": [{"name": "A", "configs": ["m1"]}, {"name": "a"}]}, origin)[0], 400)
        self.assertEqual(self.call("POST", "/api/dashboard-groups", {"groups": []}, {"Origin": "http://evil.example"})[0], 403)

    def test_changes_need_json_and_same_origin(self) -> None:
        good = {"model": "Q2_0"}
        self.assertEqual(self.call("POST", "/api/models/m1", b'{"model": "Q2_0"}', {"Content-Type": "text/plain"})[0], 415)
        status, _ = self.call("POST", "/api/models/m1", good, {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        host = f"127.0.0.1:{self.report.ui_port}"
        status, _ = self.call("POST", "/api/models/m1", good, {"Origin": f"http://{host}"})
        self.assertEqual(status, 200)
        self.assertEqual(self.call("POST", "/api/models/Bad", good)[0], 400)
        self.assertEqual(self.call("POST", "/api/models/m1", {"model": "Q2_0", "kv": "q8"})[0], 400)

    def test_allowed_hosts(self) -> None:
        self.app.allowed_hosts = server.parse_allowed_hosts("tower.local, 192.168.1.5")
        self.assertEqual(self.call("GET", "/api/status")[0], 403)
        self.assertEqual(self.call("GET", "/api/status", headers={"Host": "tower.local:8081"})[0], 200)
        self.assertEqual(self.call("GET", "/api/health")[0], 200)  # the health check uses 127.0.0.1
        self.app.allowed_hosts = server.parse_allowed_hosts("::1")
        self.assertEqual(self.call("GET", "/api/status", headers={"Host": "[::1]"})[0], 200)
        self.assertEqual(self.call("GET", "/api/status", headers={"Host": "[::1]:8081"})[0], 200)

    def test_key_only_by_post(self) -> None:
        self.assertEqual(self.call("GET", "/api/key")[0], 404)
        self.assertEqual(self.call("POST", "/api/key", {}), (200, {"api_key": "k" * 24}))
        status, body = self.call("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertNotIn("k" * 24, json.dumps(body))

    def test_manual_download_info(self) -> None:
        # A Hy4-Flash GGUF build (catalog.py manual_download): after Strata's refusal the page gets how to get it by hand
        self.assertEqual(self.call("POST", "/api/models/hg", {"model": "Q4_K_M_MTP_Q8_0", "family": "hy4-flash"})[0], 200)
        self.assertEqual(self.call("POST", "/api/models/sq", {"model": "SQ-64", "family": "hy4-flash"})[0], 200)
        rows = [{"family": "hy4-flash", "model": "Q4_K_M_MTP_Q8_0", "manual_download": True,
                 "files": [{"name": "Hy4-flash-Q4_K_M_MTP_Q8_0-00001-of-00002.gguf"}]},
                {"family": "hy4-flash", "model": "SQ-64", "manual_download": False}]
        self.app._catalog_cache.get = lambda fresh=False: {"rows": rows, "contexts": [], "error": None}
        info = self.app._manual_download_info("hg")
        self.assertIn("Hy4-flash-Q4_K_M_MTP_Q8_0-00001-of-00002.gguf", info)
        self.assertIn(str(self.app.models_root), info)
        self.assertIsNone(self.app._manual_download_info("sq"))

    def test_catalog_read_again_after_a_launch(self) -> None:
        # A load may download the model and write Strata's run settings: Strata's list ("installed") is read again
        # once the launch has ended, in the same status read that first reports it, and only once per launch.
        reads = []
        self.app._catalog_cache._compute = lambda: reads.append(1) or {"rows": [], "contexts": [], "error": None}
        self.app._catalog_cache.invalidate()
        self.assertEqual(self.call("GET", "/api/models")[0], 200)
        self.assertEqual(len(reads), 1)
        self.assertEqual(self.call("POST", "/api/models/m1", {"model": "Q2_0", "context": "64k"})[0], 200)
        self.assertEqual(self.call("POST", "/api/models/m1/load", {})[0], 202)
        self.call("GET", "/api/models")
        self.assertEqual(len(reads), 1)   # still loading: the cached list
        deadline = time.monotonic() + 10
        while self.app.launcher.launch_running() and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        self.assertFalse(self.app._model_state()["launch_running"])
        self.call("GET", "/api/models")
        self.assertEqual(len(reads), 2)   # read again after the launch
        self.app._model_state()
        self.call("GET", "/api/models")
        self.assertEqual(len(reads), 2)   # once per launch, not at every status read
        self.app.launcher.unload()

    def test_load_and_unload(self) -> None:
        self.assertEqual(self.call("POST", "/api/models/m1", {"model": "Q2_0", "context": "64k"})[0], 200)
        self.assertEqual(self.call("POST", "/api/models/m1/load", {})[0], 202)
        self.assertFalse(self.placeholder.held)
        self.assertEqual(self.call("POST", "/api/models/m1/delete", {})[0], 400)
        deadline = time.monotonic() + 10
        while self.app.launcher.launch_running() and time.monotonic() < deadline:
            time.sleep(0.05)
        status, body = self.call("GET", "/api/status")
        self.assertEqual(body["model"]["active"], "m1")
        self.assertEqual(self.call("POST", "/api/models/m1/load", {})[0], 409)
        self.assertEqual(self.call("POST", "/api/unload", {})[0], 202)
        deadline = time.monotonic() + 10
        while (self.app.launcher.active or self.app.launcher.busy) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIsNone(self.app.launcher.active)
        self.assertTrue(self.placeholder.held)
        launch = self.call("GET", "/api/logs")[1]["launch"]
        self.assertEqual(launch[-3:], ["[strata launch ended with exit code 0]", "[unload requested]", "[unload finished: stopped]"])
        status, body = self.call("GET", "/api/logs/m1")
        self.assertEqual((status, body["active"], body["launch"][-1]), (200, False, "[unload finished: stopped]"))

    def test_busy_port_not_reported_while_strata_serves(self) -> None:
        # After a load Launcher.tick() keeps trying to take the port back; with the model ready Strata's server holds
        # it, so the failed bind is expected and not an error (2026-12-10). In any other state it is reported.
        self.placeholder.error = f"Port {self.report.port} is busy (Address already in use)."
        self.assertIsNone(self.app._placeholder_error({"active": "m1", "state": "ready"}))
        self.assertIsNone(self.app._placeholder_error({"active": "m1", "state": "unknown", "busy": True}))  # unloading
        self.assertIsNone(self.app._placeholder_error({"active": "m1", "state": "stopped", "launch_running": True}))  # loading
        self.assertIsNone(self.app._placeholder_error({"active": "m1", "state": "starting"}))  # launch ended, not ready yet
        for model in ({"active": None, "state": "stopped"}, {"active": "m1", "state": "stopped"},
                      {"active": "m1", "state": "stale"}, {"active": "m1", "state": "failed", "launch_running": False},
                      {"active": None, "state": "stopped", "busy": False}):
            self.assertEqual(self.app._placeholder_error(model), self.placeholder.error, model)

    def test_models_fresh_reads_stratas_list_again(self) -> None:
        reads = []
        self.app._catalog_cache = __import__("strata_webui.core.commands", fromlist=["Cached"]).Cached(
            lambda: reads.append(1) or {"rows": [], "error": None}, float("inf"))
        self.call("GET", "/api/models")
        self.call("GET", "/api/models")
        self.assertEqual(len(reads), 1)                    # no timer: the same list
        self.call("GET", "/api/models?fresh=1")             # a view that shows what is on disk was opened
        self.assertEqual(len(reads), 2)

    def test_free_space_only_with_the_download_bar(self) -> None:
        self.app._download_size = lambda name: {"bytes": 1, "total_bytes": 2}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app.strata_models_dir = Path(tmp.name)
        self.app.launcher._active = "m1"
        self.app.launcher.launch_running = lambda: True
        try:
            self.assertIsInstance(self.app._model_state()["download"]["free_bytes"], int)
            self.app.launcher.launch_running = lambda: False
            self.assertIsNone(self.app._model_state()["download"])
        finally:
            del self.app.launcher.launch_running
            self.app.launcher._active = None

    def test_status_error_hidden_only_while_unloading(self) -> None:
        # Strata's exit-3 answer while an unload ends the engine is expected: logged, not shown (2026-12-13)
        from strata_webui.strata.launcher import RuntimeStatus
        text = "The helper program that runs this model stopped by itself, or does not answer."
        self.app.launcher.status = lambda name: RuntimeStatus("unknown", {}, text)
        self.app.launcher._active = "m1"
        try:
            self.app.launcher._busy = True
            self.assertIsNone(self.app._model_state()["error"])
            self.app.launcher._busy = False
            self.assertEqual(self.app._model_state()["error"], "Strata error: " + text)
        finally:
            self.app.launcher._busy, self.app.launcher._active = False, None

    def test_key_is_hidden_in_logs(self) -> None:
        self.app.launcher._outputs["m1"] = __import__("collections").deque(
            ["  API key        kkkkkkkkkk••••••••   (show it: ...)", "full key " + "k" * 24 + " here"])
        self.call("POST", "/api/models/m1", {"model": "Q2_0"})
        launch = self.call("GET", "/api/logs/m1")[1]["launch"]
        self.assertEqual(launch[0], "  API key        (hidden, use the API key button)   (show it: ...)")
        self.assertNotIn("k" * 24, launch[1])

    def test_model_logs(self) -> None:
        self.assertEqual(self.call("GET", "/api/logs/unknown")[0], 404)
        self.assertEqual(self.call("GET", "/api/logs/..%2Fetc")[0], 400)
        self.call("POST", "/api/models/m1", {"model": "Q2_0"})
        status, body = self.call("GET", "/api/logs/m1")
        self.assertEqual((status, body["engine"], body["engine_mtime"]), (200, [], None))
        self.app.engine_log_dir.mkdir(parents=True)
        (self.app.engine_log_dir / "m1.engine.log").write_text("old run line 1\nold run line 2\n")
        body = self.call("GET", "/api/logs/m1")[1]
        self.assertEqual(body["engine"], ["old run line 1", "old run line 2"])
        self.assertIsInstance(body["engine_mtime"], float)
        self.assertFalse(body["active"])

    def test_plan_is_nested_and_refusal_is_passed_on(self) -> None:
        self.call("POST", "/api/models/m1", {"model": "Q2_0"})
        status, body = self.call("POST", "/api/models/m1/plan", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["plan"]["plan"]["warnings"], ["512K is more than the model was trained on (256K)."])
        self.call("POST", "/api/models/m2", {"model": "nope"})
        status, body = self.call("POST", "/api/models/m2/plan", {})
        self.assertEqual((body["exit_code"], body["plan"]["ok"]), (2, False))

    def test_plan_of_unsaved_form(self) -> None:
        status, body = self.call("POST", "/api/models/draft/plan", {"config": {"model": "Q2_0", "context": "64k"}})
        self.assertEqual(status, 200)
        self.assertTrue(body["plan"]["ok"])
        self.assertNotIn("draft", self.app.store.names())  # planning saves nothing
        self.assertEqual(self.call("POST", "/api/models/draft/plan", {"config": {"model": "Q2_0", "kv": "q8"}})[0], 400)

    def test_budget_limited_to_ram_and_swap(self) -> None:
        root = Path(self._tmp.name)
        cgroup = root / "cgroup"
        cgroup.mkdir()
        (cgroup / "memory.max").write_text(f"{25 * 1024**3}\n")
        (cgroup / "memory.swap.max").write_text("max\n")
        meminfo = root / "meminfo"
        meminfo.write_text("MemTotal: 50331648 kB\nMemAvailable: 40000000 kB\nSwapTotal: 50331648 kB\nSwapFree: 50331648 kB\n")
        self.app.cgroup_dir, self.app.meminfo = cgroup, meminfo
        limits = self.call("GET", "/api/status")[1]["limits"]
        self.assertEqual(limits, {"ram_bytes": 25 * 1024**3, "ram_from": "container", "swap_bytes": 48 * 1024**3, "swap_from": "host"})
        good = {"model": "Q2_0", "ram_mode": "budget", "ram_budget_gib": 73}
        self.assertEqual(self.call("POST", "/api/models/m1", good)[0], 200)
        status, body = self.call("POST", "/api/models/m1", {**good, "ram_budget_gib": 74})
        self.assertEqual(status, 400)
        self.assertIn("at most 73 GiB", body["error"])

    def test_own_models_route(self) -> None:
        self.app.models_root = Path(self._tmp.name) / "models"
        status, body = self.call("GET", "/api/own-models")
        self.assertEqual((status, body["exists"], body["folders"]), (200, False, []))

    def test_identify_own_folder(self) -> None:
        models = Path(self._tmp.name) / "models"
        for name in ("orca", "unknown", "garbage"):
            (models / name).mkdir(parents=True)
            (models / name / "m.gguf").write_bytes(b"GGUF")
        self.app.models_root = models
        Path(os.environ["FAKE_STRATA_STATE"]).mkdir(exist_ok=True)
        status, body = self.call("POST", "/api/own-models/identify", {"path": str(models / "orca")})
        self.assertEqual((status, body["ok"], body["family"], body["model"]), (200, True, "unsloth", "UD-IQ3_XXS"))
        status, body = self.call("POST", "/api/own-models/identify", {"path": str(models / "unknown")})
        self.assertEqual((body["ok"], body["code"], body["message"]), (False, 5, "Strata error: These files cannot be used as they are."))
        status, body = self.call("POST", "/api/own-models/identify", {"path": str(models / "garbage")})
        self.assertFalse(body["ok"])
        self.assertIn("could not check", body["message"])
        log = Path(os.environ["FAKE_STRATA_STATE"]) / "identify.log"
        self.call("POST", "/api/own-models/identify", {"path": str(models / "orca")})   # kept: not asked again
        self.assertEqual(log.read_text().count("/orca\n"), 1)
        (models / "orca" / "m.gguf").write_bytes(b"GGUF more")                       # changed files: asked again
        self.call("POST", "/api/own-models/identify", {"path": str(models / "orca")})
        self.assertEqual(log.read_text().count("/orca\n"), 2)
        for bad in ({"path": "/etc"}, {"path": str(models)}, {}):
            self.assertEqual(self.call("POST", "/api/own-models/identify", bad)[0], 400)

    def test_load_blocked_by_failed_checks(self) -> None:
        self.report.errors.append("engine not usable")
        self.call("POST", "/api/models/m1", {"model": "Q2_0"})
        status, body = self.call("POST", "/api/models/m1/load", {})
        self.assertEqual(status, 409)
        self.assertIn("start checks failed", body["error"])


if __name__ == "__main__":
    unittest.main()
