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
import tomllib
import unittest
from unittest import mock
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import model_config  # noqa: E402
from strata_webui.web import settings  # noqa: E402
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

    def test_test_system(self) -> None:
        """TEST_SYSTEM=true: the page and its tab icon carry a red TEST, without it nothing differs."""
        def get(path: str) -> bytes:
            conn = http.client.HTTPConnection("127.0.0.1", self.report.ui_port, timeout=5)
            try:
                conn.request("GET", path)
                return conn.getresponse().read()
            finally:
                conn.close()
        normal_logo = get("/logo.svg")
        self.assertNotIn(b'<body class="test-system">', get("/"))
        self.app.test_system = True
        self.assertIn(b'<body class="test-system">', get("/"))
        self.assertNotEqual(get("/logo.svg"), normal_logo)
        self.assertIn(b"<svg", get("/logo.svg"))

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
        self.assertEqual((root / "config" / "supervisor-settings" / "last-seen-version").read_text(), "1.0.5\n")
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
        self.assertTrue((root / "config" / "supervisor-settings" / "model-config-groups.toml").is_file())
        self.assertEqual(self.call("POST", "/api/dashboard-groups", {"groups": [{"name": "A", "configs": ["m1"]}, {"name": "a"}]}, origin)[0], 400)
        self.assertEqual(self.call("POST", "/api/dashboard-groups", {"groups": []}, {"Origin": "http://evil.example"})[0], 403)

    def _own_config_dir(self) -> Path:
        self.app.config_dir = Path(self._tmp.name) / "config"
        self.app.config_dir.mkdir(exist_ok=True)
        self.app.owner = Owner(os.getuid(), os.getgid())
        return self.app.config_dir / "supervisor-settings"

    def test_settings_route(self) -> None:
        folder = self._own_config_dir()
        origin = {"Origin": f"http://127.0.0.1:{self.report.ui_port}"}
        default = {s: settings.defaults(s) for s in settings.FILES}
        status, data = self.call("GET", "/api/settings")
        self.assertEqual((status, data["settings"], data["errors"]), (200, default, []))
        self.assertFalse(folder.exists())                                  # looking writes nothing
        now = self.call("GET", "/api/status")[1]
        self.assertEqual(now["disks"], [])
        self.assertEqual(now["dashboard"], dict.fromkeys(("load", "memory", "disks", "phase", "speed", "queue", "context", "drafter", "experts"), True))
        chosen = {"disks": {"monitor": {"ids": ["naa.gone"]}}}
        self.assertEqual(self.call("POST", "/api/settings", chosen, origin), (200, {"settings": chosen}))
        self.assertEqual([p.name for p in folder.iterdir()], ["disks.toml"])   # only the file that changed
        self.assertEqual(self.call("GET", "/api/status")[1]["disks"], [{"id": "naa.gone", "found": False}])
        self.assertEqual(self.call("POST", "/api/settings", {"dashboard": {"model-tiles": {"speed": False}}}, origin)[0], 200)
        self.assertEqual([k for k, v in self.call("GET", "/api/status")[1]["dashboard"].items() if not v], ["speed"])
        self.assertEqual(self.call("GET", "/api/settings")[1]["settings"]["disks"], chosen["disks"])
        for bad in ({"disks": {"monitor": {"ids": "sda"}}}, {"disks": {"monitor": {"ids": [""]}}}, {"disks": {"monitor": []}}, {"disks": []},
                    {"dashboard": {"view": {"load": "no"}}}, {"other": {}}):
            self.assertEqual(self.call("POST", "/api/settings", bad, origin)[0], 400, bad)
        self.assertEqual(self.call("POST", "/api/settings", chosen, {"Origin": "http://evil.example"})[0], 403)
        (folder / "disks.toml").write_text("[monitor\n")                   # broken by hand: shown, never overwritten, only this section
        data = self.call("GET", "/api/settings")[1]
        self.assertEqual(len(data["errors"]), 1)
        self.assertIn("disks.toml cannot be read", data["errors"][0])
        self.assertFalse(data["settings"]["dashboard"]["model-tiles"]["speed"])
        self.assertEqual(self.call("GET", "/api/status")[1]["disks"], [])
        self.assertEqual(self.call("POST", "/api/settings", chosen, origin)[0], 400)
        self.assertEqual((folder / "disks.toml").read_text(), "[monitor\n")
        self.assertEqual(self.call("POST", "/api/settings", {"dashboard": {}}, origin)[0], 200)

    def test_page_views(self) -> None:
        folder = self._own_config_dir()
        def views() -> dict:
            return self.call("GET", "/api/settings")[1]["settings"]["page-views"]
        self.assertEqual(views()["configs"], {"view": "groups", "folded": [], "ungrouped_folded": True})
        for change in ({"configs": {"view": "model"}}, {"models": {"folded": ["qwen4-35b-a3b", "other:"]}},
                       {"configs": {"folded": ["group:Ä \"1\"", "own:/models/a b"]}}):
            self.assertEqual(self.call("POST", "/api/settings", {"page-views": change})[0], 200)   # the other names stay
        self.assertEqual(views()["configs"], {"view": "model", "folded": ["group:Ä \"1\"", "own:/models/a b"], "ungrouped_folded": True})
        self.assertEqual(views()["models"]["folded"], ["qwen4-35b-a3b", "other:"])
        before = (folder / "page-views.toml").read_text()
        for bad in ({"configs": {"view": "list"}}, {"configs": {"view": ["model"]}}, {"models": {"folded": "a"}}, {"sidebar": {"configs_folded": 1}}):
            self.assertEqual(self.call("POST", "/api/settings", {"page-views": bad})[0], 400, bad)
        self.assertEqual((folder / "page-views.toml").read_text(), before)

    def test_download_settings(self) -> None:
        folder = self._own_config_dir()
        held = self.app._downloads_held_back
        self.assertIsNone(held())                                          # the defaults: as before
        def save(**tables: dict) -> int:
            return self.call("POST", "/api/settings", {"downloads": tables})[0]
        with mock.patch.object(api.time, "strftime", side_effect=lambda f, *a: {"%H:%M": self.clock}.get(f, "x")):
            self.assertEqual(save(window={"enabled": True}), 200)          # 22:00 to 06:00
            for self.clock, free in (("21:59", False), ("22:00", True), ("00:00", True), ("05:59", True), ("06:00", False)):
                self.assertEqual(held() is None, free, self.clock)
            self.assertEqual(held(), "waiting: downloads run from 22:00 to 06:00")
            self.assertEqual(save(window={"from": "09:00", "to": "17:30"}), 200)
            for self.clock, free in (("08:59", False), ("09:00", True), ("17:29", True), ("17:30", False)):
                self.assertEqual(held() is None, free, self.clock)
            self.assertEqual(save(window={"to": "09:00"}), 200)             # two equal times: the whole day
            for self.clock in ("08:59", "09:00", "23:00"):
                self.assertIsNone(held())
            self.assertEqual(save(window={"enabled": False}), 200)
            self.assertIsNone(held())
        for bad in ({"from": "24:00"}, {"from": "9:00"}, {"to": 6}, {"enabled": "yes"}):
            self.assertEqual(save(window=bad), 400, bad)
        self.assertEqual(save(queue={"beside_loaded_model": False}), 200)
        self.assertIsNone(held())
        with mock.patch.object(api.AppState, "_model_there", return_value="m1"):
            self.assertEqual(held(), "waiting: m1 is loaded")
            self.assertEqual(self.call("GET", "/api/status")[1]["downloads"]["held_back"], held())   # for the question before a download
            self.assertEqual(save(queue={"beside_loaded_model": True}), 200)
            self.assertIsNone(held())
        (folder / "downloads.toml").write_text("[window\n")
        self.assertIsNone(held())
        self.assertRegex(self.call("GET", "/api/settings")[1]["clock"]["time"], r"^\d\d:\d\d$")

    def test_settings_toml(self) -> None:
        folder = self._own_config_dir()
        url, path = "/api/settings/toml/dashboard", folder / "dashboard.toml"
        status, data = self.call("GET", url)
        self.assertEqual((status, data["file"], data["error"]), (200, str(path), None))
        self.assertEqual(tomllib.loads(data["text"]), settings.defaults("dashboard"))     # no file yet: the defaults
        text = "# mine\n[view]\nload = false  # not needed\n"
        self.assertEqual(self.call("POST", url, {"text": text}), (200, {"saved": "dashboard"}))
        self.assertEqual(path.read_text(), text)                           # as typed, comments too
        self.assertFalse(self.call("GET", "/api/status")[1]["dashboard"]["load"])
        shown = self.call("GET", url)[1]["text"]                            # every setting, also those not in the file
        self.assertTrue(shown.startswith("# mine\n[view]\nmemory = true\ndisks = true\nload = false  # not needed\n"), shown)
        self.assertIn("\n[model-tiles]\n", shown)
        self.assertEqual(settings.completed("dashboard", shown), shown)
        self.assertEqual(path.read_text(), text)                           # looking writes nothing
        odd = "view = {load = false}\n"                                     # written another way: never made invalid
        self.assertFalse(settings.clean("dashboard", tomllib.loads(settings.completed("dashboard", odd)))["view"]["load"])
        for bad, why in (("[view\n", "line 1"), ("[view]\nlaod = true\n", "view.laod"), ("[vew]\n", "Unknown settings: vew"),
                         ("[view]\nload = 1\n", "true or false"), (None, "text")):
            status, data = self.call("POST", url, {"text": bad})
            self.assertEqual(status, 400)
            self.assertIn(why, data["error"])
        self.assertEqual(path.read_text(), text)
        path.write_text("[view\n")                                         # a broken file opens and can be put right
        data = self.call("GET", url)[1]
        self.assertEqual(data["text"], "[view\n")
        self.assertIn("cannot be read", data["error"])
        self.assertEqual(self.call("POST", url, {"text": text})[0], 200)
        self.assertEqual(self.call("GET", "/api/settings")[1]["errors"], [])
        self.assertEqual(self.call("GET", "/api/settings/toml/other")[0], 404)

    def test_config_groups_toml(self) -> None:
        folder = self._own_config_dir()
        url = "/api/settings/toml/model-config-groups"
        self.assertEqual(tomllib.loads(self.call("GET", url)[1]["text"]), {})
        text = '# mine\n[[group]]\nname = "Coding"\nconfigs = ["m1"]\n'
        self.assertEqual(self.call("POST", url, {"text": text})[0], 200)
        self.assertEqual((folder / "model-config-groups.toml").read_text(), text)
        self.assertEqual(self.call("GET", "/api/dashboard-groups")[1]["groups"], [{"name": "Coding", "configs": ["m1"]}])
        for bad, why in (('[[group]]\nname = "A"\nconfig = []\n', "group.config"), ("[groups]\n", "Unknown settings: groups"),
                         ("[[group]]\n", "needs a name"), ("[[group]\n", "line 1"), ("group = 1\n", "must be a list")):
            status, data = self.call("POST", url, {"text": bad})
            self.assertEqual(status, 400)
            self.assertIn(why, data["error"])
        self.assertEqual((folder / "model-config-groups.toml").read_text(), text)

    def test_config_toml(self) -> None:
        self.assertEqual(self.call("POST", "/api/models/t1", {"model": "Q2_0"})[0], 200)
        status, data = self.call("GET", "/api/models/t1/toml")
        self.assertEqual(status, 200)
        path = Path(data["file"])
        self.assertEqual(data["text"], path.read_text())
        text = '# mine\nmodel = "Q2_0"\ncontext = "64k"  # enough'
        self.assertEqual(self.call("POST", "/api/models/t1/toml", {"text": text}), (200, {"saved": "t1"}))
        self.assertEqual(path.read_text(), text + "\n")
        config = next(c for c in self.call("GET", "/api/models")[1]["configs"] if c["name"] == "t1")["config"]
        self.assertEqual(config["context"], "64k")
        for bad, why in (('model = "Q2_0', "line 1"), ('model = "Q2_0"\ncontxt = "64k"', "Unknown settings: contxt"),
                         ('model = "Q2_0"\ncontext = "much"', "not a context size"), ("", "Set a version")):
            status, data = self.call("POST", "/api/models/t1/toml", {"text": bad})
            self.assertEqual(status, 400)
            self.assertIn(why, data["error"])
        self.assertEqual(path.read_text(), text + "\n")
        path.write_text("model = \n")                                      # broken by hand: opens, and can be put right
        self.assertEqual(self.call("GET", "/api/models/t1/toml")[1]["text"], "model = \n")
        self.assertEqual(self.call("POST", "/api/models/t1/toml", {"text": text})[0], 200)
        for method, body in (("GET", None), ("POST", {"text": text})):
            self.assertEqual(self.call(method, "/api/models/nobody/toml", body)[0], 400)   # no new config this way
            self.assertEqual(self.call(method, "/api/models/..%2Fx/toml", body)[0], 400)

    def test_rename(self) -> None:
        root = Path(self._tmp.name)
        self.app.config_dir = root / "config"
        self.app.owner = Owner(os.getuid(), os.getgid())
        launch, conf, runtime = (root / d for d in ("data/state/strata/launch", "data/config/strata", "data/state/strata/runtime"))
        presets, profiles = conf / "launch-presets", conf / "profiles"
        self.app.engine_log_dir, self.app.data_dir = launch, root / "data"
        for folder in (root / "config", launch, presets, runtime, profiles / ".history" / "launch-old-one", profiles / ".history" / "launch-other"):
            folder.mkdir(parents=True, exist_ok=True)
        for name in ("old-one", "other"):
            self.assertEqual(self.call("POST", f"/api/models/{name}", {"model": "Q2_0", "notes": name})[0], 200)
        groups = [{"name": "G", "configs": ["other", "old-one"]}]
        self.assertEqual(self.call("POST", "/api/dashboard-groups", {"groups": groups})[0], 200)
        logs = {**{launch / f"old-one.engine.log{e}": launch / f"new-one.engine.log{e}" for e in ("", ".1")},
                **{runtime / f"launch-old-one{e}": runtime / f"launch-new-one{e}" for e in (".server.log", ".server.log.1", ".host.log")}}
        mine = [*logs, *(launch / f"old-one{e}" for e in (".json", ".choices.json")), presets / "old-one.json",
                profiles / "launch-old-one.json", profiles / ".launch-old-one.lock", profiles / ".history" / "launch-old-one" / "a.json"]
        others = [launch / "other.json", launch / "old-one-2.json", presets / "other.json", profiles / "launch-other.json",
                  profiles / ".history" / "launch-other" / "a.json", runtime / "launch-other.server.log", runtime / ".activity.lock"]
        for path in mine + others:
            path.write_text(path.name)
        (launch / "new-one.engine.log").write_text("of a config deleted earlier")
        self.app.launcher._outputs["old-one"] = deque(["last load"])
        # refused: nothing changes
        self.assertEqual(self.call("POST", "/api/models/old-one/rename", {"to": "other"})[0], 400)
        for bad in ({"to": "Bad Name"}, {"to": "../x"}, {}, {"to": 3}, {"to": "new-one", "config": {"model": "Q2_0", "kv": "no"}}):
            self.assertEqual(self.call("POST", "/api/models/old-one/rename", bad)[0], 400, bad)
        self.assertEqual(self.call("POST", "/api/models/missing/rename", {"to": "new-one"})[0], 400)
        self.assertEqual(self.call("POST", "/api/models/missing/rename", {"to": "new-one", "config": {"model": "Q2_0"}})[0], 400)
        self.app.launcher._active = "old-one"
        self.assertEqual(self.call("POST", "/api/models/old-one/rename", {"to": "new-one"})[0], 400)
        self.app.launcher._active = None
        self.assertEqual(self.app.store.names(), ["old-one", "other"])
        self.assertTrue(all(p.is_file() for p in mine))
        # renamed: settings of the form, place in the group, Strata's files of the old name only
        status, data = self.call("POST", "/api/models/old-one/rename", {"to": "new-one", "config": {"model": "IQ3_S", "notes": "n"}})
        self.assertEqual((status, data), (200, {"renamed": "old-one", "to": "new-one"}))
        self.assertEqual(self.app.store.names(), ["new-one", "other"])
        self.assertEqual((self.app.store.load("new-one").model, self.app.store.load("other").notes), ("IQ3_S", "other"))
        self.assertEqual(self.call("GET", "/api/dashboard-groups")[1]["groups"], [{"name": "G", "configs": ["other", "new-one"]}])
        self.assertFalse(any(p.exists() for p in [*mine, profiles / ".history" / "launch-old-one"]))
        self.assertTrue(all(p.is_file() for p in others))
        self.assertEqual([new.read_text() for new in logs.values()], [old.name for old in logs])   # the logs go along
        self.assertEqual(self.app.launcher.output("new-one"), ["last load"])
        self.assertEqual(self.call("POST", "/api/models/new-one/rename", {"to": "third"})[0], 200)   # the name alone
        self.assertEqual(self.app.store.load("third").model, "IQ3_S")
        # deleted: everything under its name goes, logs too; other configs' files stay
        third = [Path(str(p).replace("old-one", "third")) for p in mine]
        for path in third:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        self.app.launcher._active = "third"
        self.assertEqual(self.call("POST", "/api/models/third/delete", {})[0], 400)                  # loaded: nothing goes
        self.app.launcher._active = None
        self.assertTrue(all(p.is_file() for p in third))
        self.assertEqual(self.call("POST", "/api/models/third/delete", {}), (200, {"deleted": "third"}))
        self.assertFalse(any(p.exists() for p in [*third, profiles / ".history" / "launch-third"]))
        self.assertTrue(all(p.is_file() for p in others))
        self.assertEqual(self.call("GET", "/api/dashboard-groups")[1]["groups"], [{"name": "G", "configs": ["other"]}])

    def test_engine_log_is_rotated_before_a_load(self) -> None:
        self.app.engine_log_dir = Path(self._tmp.name) / "launch"
        self.app.engine_log_dir.mkdir()
        log, old = (self.app.engine_log_dir / f"m1.engine.log{e}" for e in ("", ".1"))
        self.app._rotate_engine_log("m1")                                   # no log yet
        log.write_bytes(b"a" * api.ENGINE_LOG_MAX_BYTES)
        self.app._rotate_engine_log("m1")
        self.assertEqual((log.exists(), old.exists()), (True, False))       # not over the limit
        old.write_text("older")
        log.write_bytes(b"b" * (api.ENGINE_LOG_MAX_BYTES + 1))
        self.app._rotate_engine_log("m1")
        self.assertEqual((log.exists(), old.stat().st_size), (False, api.ENGINE_LOG_MAX_BYTES + 1))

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

    def hy41_app(self) -> Path:
        """A catalog with one Hy4.1-Flash build and an empty models folder; returns the family's folder."""
        models = Path(self._tmp.name) / "Strata-data" / "models"
        (models / "hy4-flash").mkdir(parents=True)
        self.app.strata_models_dir = models
        files = [{"name": n, "bytes": b} for n, b in (("Hy4.1-flash-IQ2_CH-00001-of-00002.gguf", 62_000_000_000),
                 ("Hy4.1-flash-IQ2_CH-00002-of-00002.gguf", 63_000_000_000), ("Hy4.1-flash-DFly2.1-Q8_0.gguf", 900_000_000),
                 ("mmproj-Hy4.1-flash-bf16.gguf", 1_000_000_000))]
        rows = [{"family": "hy4-flash", "model": "IQ2_CH", "hy41": True, "native": "hy4", "folder": "hy4-flash",
                 "installed": False, "download_gb": 127, "files": files}]
        self.app._catalog_cache.get = lambda fresh=False: {"rows": rows, "contexts": [], "error": None}
        return models / "hy4-flash"

    def test_hy41_is_downloaded_by_the_setup_first(self) -> None:
        folder = self.hy41_app()
        make = lambda **v: model_config.from_dict({"model": "IQ2_CH", "family": "hy4-flash", **v}, (Path("/models"),))  # noqa: E731
        first = folder / "Hy4.1-flash-IQ2_CH-00001-of-00002.gguf"
        cfg, setup = self.app._hy41_launch(make(vision="gpu", gpu_roles="0=off,1=main"))
        self.assertEqual(cfg.model_path, str(first))
        self.assertEqual(setup, ["--family", "hy4-flash", "--model", "IQ2_CH", "--vision", "yes", "--gpu", "1"])
        self.assertEqual(self.app._hy41_launch(make(mtp="off"))[1],
                         ["--family", "hy4-flash", "--model", "IQ2_CH", "--vision", "no", "--mtp", "off"])
        # only what this config needs counts: neither the picture reader nor the drafter when both are off
        for n in ("00001", "00002"):
            (folder / f"Hy4.1-flash-IQ2_CH-{n}-of-00002.gguf").write_bytes(b"x")
        self.assertIsNone(self.app._hy41_launch(make(mtp="off"))[1])
        self.assertIsNotNone(self.app._hy41_launch(make())[1])
        (folder / "Hy4.1-flash-DFly2.1-Q8_0.gguf").write_bytes(b"x")
        self.assertIsNone(self.app._hy41_launch(make())[1])
        (folder / "Hy4.1-flash-IQ2_CH-00002-of-00002.gguf.part").write_bytes(b"")   # half a download
        self.assertIsNotNone(self.app._hy41_launch(make())[1])
        # Hy4.0's builds and other families stay as they are
        old = model_config.from_dict({"model": "SQ-64", "family": "hy4-flash"}, (Path("/models"),))
        self.assertEqual(self.app._hy41_launch(old), (old, None))

    def test_hy41_keeps_the_older_picture_reader(self) -> None:
        # Strata 0.2.45 offers a new reader file and its setup takes the old one when it is there: nothing is missing then
        folder = self.hy41_app()
        row = self.app._catalog_cache.get()["rows"][0]
        row["files"][3] = {"name": "mmproj-Hy4.1-flash-Q8_0.gguf", "bytes": 784_523_840}
        row["old_files"] = ["mmproj-Hy4.1-flash-bf16.gguf"]
        for f in row["files"][:3]:
            (folder / f["name"]).write_bytes(b"x")
        cfg = model_config.from_dict({"model": "IQ2_CH", "family": "hy4-flash", "vision": "on"}, (Path("/models"),))
        self.assertIsNotNone(self.app._hy41_launch(cfg)[1])
        (folder / "mmproj-Hy4.1-flash-bf16.gguf").write_bytes(b"x")
        self.assertIsNone(self.app._hy41_launch(cfg)[1])

    def test_flash_and_qwen36_downloads_are_counted_by_their_pieces(self) -> None:
        models = Path(self._tmp.name) / "Strata-data" / "models"
        folder = models / "qwen36-UD-Q4_K_XL"
        folder.mkdir(parents=True)
        self.app.strata_models_dir = models
        files = [{"name": "qwen36-UD-Q4_K_XL/m.gguf", "bytes": 1000, "vision": False}, {"name": "mmproj.gguf", "bytes": 50, "vision": True}]
        rows = [{"family": "qwen36", "model": "UD-Q4_K_XL", "folder": "qwen36-UD-Q4_K_XL", "download_gb": 0.1, "download_files": files}]
        self.app._catalog_cache.get = lambda fresh=False: {"rows": rows, "contexts": [], "error": None}
        for name, vision in (("on", "on"), ("off", "off")):
            self.assertEqual(self.call("POST", f"/api/models/{name}", {"model": "UD-Q4_K_XL", "family": "qwen36", "vision": vision})[0], 200)
        (folder / "m.gguf.part").write_bytes(b"x" * 1000)       # full length at once, two of ten pieces are there
        (folder / "m.gguf.part.chunks").write_text(json.dumps({"v": 1, "total": 1000, "chunk": 100, "done": [[0, 1], [5, 6]]}))
        size = self.app._download_size("on")
        self.assertEqual((size["bytes"], size["total_bytes"], size["exact"], size["writing"]), (200, 1050, True, True))
        self.assertEqual(self.app._download_size("off")["total_bytes"], 1000)
        (models / "mmproj.gguf").write_bytes(b"x" * 50)         # beside the model's folder
        self.assertEqual(self.app._download_size("on")["bytes"], 250)
        rows[0]["download_files"] = None                         # no sizes: the folder, not exact
        self.assertNotIn("exact", self.app._download_size("on"))

    def revision_app(self, new_bytes: int = 10) -> Path:
        """An installed Unsloth build of Qwen4 with the file published before the one Strata downloads now."""
        root = Path(self._tmp.name)
        self.app.strata_models_dir = root / "Strata-data" / "models"
        folder = self.app.strata_models_dir / "qwen4-35b-a3b"
        folder.mkdir(parents=True)
        (folder / "m.gguf").write_bytes(b"old")
        (folder / "m.gguf.done").write_text(f"sha256 {'a' * 64}")
        rows = [{"family": "qwen4-35b-a3b", "model": "UD-IQ3_XXS", "folder": "qwen4-35b-a3b", "native": "qwen4", "installed": True,
                 "update": False, "download_gb": 0.1, "files": [{"name": "m.gguf", "bytes": new_bytes}], "old_files": [],
                 "shard1_pins": {"file": "m.gguf", "pins": [[new_bytes, "b" * 64], [3, "a" * 64]], "newer": True}}]
        self.app._catalog_cache.get = lambda fresh=False: {"rows": rows, "contexts": [], "error": None}
        self.app.launcher._python, self.app.launcher._setup_py = Path(sys.executable), FAKE
        return folder

    def update_revision(self, folder: Path) -> dict:
        self.assertEqual(self.call("POST", "/api/model-files/update", {"path": str(folder / "m.gguf")})[0], 200)
        deadline = time.monotonic() + 10
        while self.app.launcher.install_running() and time.monotonic() < deadline:
            time.sleep(0.02)
        return self.call("GET", "/api/model-files")[1]

    def test_newer_file_of_the_same_name(self) -> None:
        folder = self.revision_app()
        self.assertTrue(self.app.models()["catalog"]["rows"][0]["update"])
        entry = self.call("GET", "/api/model-files")[1]["strata"][0]
        self.assertTrue(entry["update"]["revision"])
        self.assertTrue(entry["update"]["supervisor"].startswith("Strata Supervisor info: Update available: Unsloth"))
        self.app.launcher._env["FAKE_INSTALL_FILE"] = f"{folder / 'm.gguf'}|{'b' * 64}"
        found = self.update_revision(folder)
        self.assertEqual((found["update_run"]["exit_code"], found["update_run"]["what"]), (0, "revision"))
        self.assertNotIn("update", found["strata"][0])
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["m.gguf", "m.gguf.done"])
        self.assertEqual((folder / "m.gguf").read_text(), "newer file")
        self.assertFalse(self.app.models()["catalog"]["rows"][0]["update"])

    def test_newer_file_is_offered_without_run_settings(self) -> None:
        # a new image with another engine: the start checks removed the run settings, so Strata says "not installed"
        folder = self.revision_app()
        row = self.app._catalog_cache.get()["rows"][0]
        row["installed"] = False
        self.assertTrue(self.app.models()["catalog"]["rows"][0]["update"])
        self.assertTrue(self.call("GET", "/api/model-files")[1]["strata"][0]["update"]["revision"])
        self.app.launcher._env["FAKE_INSTALL_FILE"] = f"{folder / 'm.gguf'}|{'b' * 64}"
        self.assertNotIn("update", self.update_revision(folder)["strata"][0])
        self.assertEqual((folder / "m.gguf").read_text(), "newer file")
        (folder / "m.gguf").unlink()                                    # no file: nothing to update
        self.assertFalse(self.app.models()["catalog"]["rows"][0]["update"])

    def test_newer_file_that_fails_keeps_the_old_one(self) -> None:
        folder = self.revision_app()
        self.app.launcher._env["FAKE_INSTALL_RESULT"] = "failed"
        found = self.update_revision(folder)
        self.assertEqual(found["update_run"]["error"], "Strata error: The download did not check out.")
        self.assertTrue(found["strata"][0]["update"]["revision"])       # still offered
        self.assertEqual((folder / "m.gguf").read_bytes(), b"old")

    def test_newer_file_without_room_waits_paused(self) -> None:
        folder = self.revision_app(new_bytes=10**18)
        status, body = self.call("POST", "/api/model-files/update", {"path": str(folder / "m.gguf")})
        self.assertEqual(status, 200)
        self.assertIn("not enough space", body["no_room"])
        waiting = self.app.downloads.snapshot()["waiting"][0]
        self.assertTrue(waiting["held"] and waiting["no_room"])
        self.assertEqual((folder / "m.gguf").read_bytes(), b"old")

    def test_older_file_counts_as_whole(self) -> None:
        # Strata 0.2.46 uses the older file as it is: with the new file's size the bar would stop short of 100 %
        folder = self.revision_app()
        self.assertEqual(self.call("POST", "/api/models/q", {"model": "UD-IQ3_XXS", "family": "qwen4-35b-a3b"})[0], 200)
        size = self.app._download_size("q")
        self.assertEqual((size["bytes"], size["total_bytes"]), (3, 3))
        (folder / "m.gguf").unlink()
        self.assertEqual(self.app._download_size("q")["total_bytes"], 10)

    def test_hy41_keeps_the_main_card_first(self) -> None:
        # Strata 0.2.47 keeps the order of --gpu; before, it needed CUDA_VISIBLE_DEVICES (removed)
        self.hy41_app()
        make = lambda **v: model_config.from_dict({"model": "IQ2_CH", "family": "hy4-flash", **v}, (Path("/models"),))  # noqa: E731
        self.app.report.backend = "cuda"
        run = self.app._hy41_launch(make(gpu_roles="0=helper,1=main", extra_set=["seed=1"]))[0]
        self.assertEqual(run.extra_set, ["seed=1"])
        flags = model_config.to_flags(run)
        self.assertEqual(flags[flags.index("--gpu") + 1], "1,0")

    def test_before_a_load_inkling_gets_its_pictures_back(self) -> None:
        # Strata 0.2.49: setup without pictures leaves "ui_vision_enabled": false behind, and its server then reads none
        make = lambda **v: model_config.from_dict({"model": "SQ-10", "family": "inkling-2-mini", **v}, (Path("/models"),))  # noqa: E731
        folder = Path(self._tmp.name) / "install"
        folder.mkdir()
        path = folder / "strata-inkling-2-mini-sq-10.json"
        with mock.patch.dict(os.environ, {"STRATA_INSTALL_DIR": str(folder)}):
            for vision, kept in (("off", True), ("on", False)):
                path.write_text('{"args": ["--native", "x"], "ui_vision_enabled": false}', encoding="utf-8")
                self.app._before_load("m", make(vision=vision))
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                                 {"args": ["--native", "x"], **({"ui_vision_enabled": False} if kept else {})})
            self.assertEqual([p.name for p in folder.iterdir()], [path.name])
            path.write_text("broken", encoding="utf-8")
            self.app._before_load("m", make(vision="on"))           # left for Strata's setup
            path.unlink()
            self.app._before_load("m", make(vision="on"))           # not installed yet

    def test_hy41_small_engram_table(self) -> None:
        folder = self.hy41_app()
        trunk, big, small = "Hy4.1-flash-GSQ-RCO-IQ2_XXS.gguf", "Hy4.1-flash-Engram-BF16.gguf", model_config.HY4_SMALL_ENGRAM
        row = {"family": "hy4-flash", "model": "GSQ-RCO-IQ2_XXS", "hy41": True, "native": "hy4", "folder": "hy4-flash", "installed": False,
               "files": [{"name": trunk, "bytes": 44}, {"name": big, "bytes": 127}],
               "option_files": {"iq4_nl": {"name": small, "bytes": 36, "replaces": big}, "bf16": {"name": big, "bytes": 127, "replaces": big}}}
        self.app._catalog_cache.get = lambda fresh=False: {"rows": [row], "contexts": [], "error": None}
        make = lambda **v: model_config.from_dict({"model": "GSQ-RCO-IQ2_XXS", "family": "hy4-flash", **v}, (Path("/models"),))  # noqa: E731
        for name in (trunk, big):
            (folder / name).write_bytes(b"x")
        self.assertIsNone(self.app._hy41_launch(make())[1])
        self.assertIsNone(self.app._hy41_launch(make(hy4_engram="bf16"))[1])
        cfg, setup = self.app._hy41_launch(make(hy4_engram="iq4_nl"))   # its own table is missing
        self.assertEqual(setup[-2:], ["--engram-quant", "iq4_nl"])
        self.assertEqual(sorted(f["name"] for f in self.app._hy41_files(cfg)[1]), sorted([trunk, small]))
        (folder / small).write_bytes(b"x")
        cfg, setup = self.app._hy41_launch(make(hy4_engram="iq4_nl"))
        self.assertIsNone(setup)
        self.assertEqual(model_config.to_flags(cfg)[-2:], ["--engram", str(folder / small)])   # both are there: said by name
        for wrong in ({"model": "IQ2_CH"}, {"hy4_engram": "q8"}, {"model_path": "/models/hy"}):
            with self.assertRaises(model_config.ConfigError):
                make(**{"hy4_engram": "iq4_nl", **wrong})

    def test_hy41_plan_and_on_disk(self) -> None:
        folder = self.hy41_app()
        body = {"model": "IQ2_CH", "family": "hy4-flash", "vision": "on"}
        status, plan = self.call("POST", "/api/models/hy/plan", {"config": body})
        self.assertEqual(status, 200)
        self.assertIn("Still to download: 126.9 GB", plan["info"])
        with (folder / "Hy4.1-flash-IQ2_CH-00001-of-00002.gguf.part").open("wb") as part:
            part.truncate(12_000_000_000)                       # sparse: takes no space
        self.assertIn("Still to download: 114.9 GB", self.call("POST", "/api/models/hy/plan", {"config": body})[1]["info"])
        (folder / "Hy4.1-flash-IQ2_CH-00001-of-00002.gguf.part").unlink()
        row = lambda: self.call("GET", "/api/models")[1]["catalog"]["rows"][0]  # noqa: E731
        self.assertFalse(row()["installed"])
        for n in ("00001", "00002"):
            (folder / f"Hy4.1-flash-IQ2_CH-{n}-of-00002.gguf").write_bytes(b"x")
        self.assertTrue(row()["installed"])

    def test_hy41_speed_health(self) -> None:
        self.hy41_app()
        for name, model in (("hy", "IQ2_CH"), ("sq", "SQ-64")):
            self.assertEqual(self.call("POST", f"/api/models/{name}", {"model": model, "family": "hy4-flash"})[0], 200)
        calls = []

        def runner(args: list[str], _timeout: float) -> tuple[int, str]:
            calls.append(args)
            return 0, json.dumps({"ok": True, "running": [{"name": "hy", "speed_health": {"summary": "VRAM experts: 90% hit"}}]})
        self.app.runner = runner
        self.assertEqual(self.app._speed_health("hy"), "Strata info: VRAM experts: 90% hit")
        self.app._speed_health("hy")
        self.assertEqual(len(calls), 1)                         # once a minute, not at every poll
        self.assertIsNone(self.app._speed_health("sq"))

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
