"""Tests for the download queue (web/downloads.py) and what the API makes of it. Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_web  # noqa: E402
from strata_webui.strata import model_config as mc  # noqa: E402
from strata_webui.strata.launcher import LaunchError  # noqa: E402
from strata_webui.web import api  # noqa: E402
from strata_webui.web.downloads import DownloadQueue, Item  # noqa: E402


class FakeLauncher:
    def __init__(self) -> None:
        self.busy = self.loading = self.run = False
        self.end = {"exit_code": 0, "cancelled": False, "error": None}

    def launch_running(self) -> bool:
        return self.loading

    def install_running(self) -> bool:
        return self.run

    def install_state(self) -> dict:
        return {"running": self.run, **self.end}

    def cancel_install(self) -> None:
        self.end, self.run = {"exit_code": 130, "cancelled": True, "error": None}, False


class QueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.launcher = FakeLauncher()
        self.blocked: set[str] = set()
        self.full: set[str] = set()
        self.held_back: str | None = None
        self.discarded: list[str] = []
        self.started: list[str] = []
        self.refuse: dict[str, Exception] = {}
        self.queue = DownloadQueue(self.launcher, self.start, lambda i: "waiting" if i.key in self.blocked else None,
                                   lambda item, run: None, lambda text: f"tagged {text}",
                                   lambda i: "full" if i.key in self.full else None, lambda i: self.discarded.append(i.key), lambda: self.held_back)

    def start(self, item: Item) -> None:
        if item.key in self.refuse:
            raise self.refuse[item.key]
        self.started.append(item.key)
        self.launcher.run = True
        self.launcher.end = {"exit_code": 0, "cancelled": False, "error": None}

    def add(self, *keys: str) -> list[int]:
        return [self.queue.add(Item("download", k, "f", k, k)).id for k in keys]

    def end(self, code: int = 0) -> None:
        self.launcher.run, self.launcher.end = False, {"exit_code": code, "cancelled": False, "error": None}
        self.queue.tick()

    def keys(self) -> list[str]:
        return [i.key for i in self.queue.waiting]

    def test_one_at_a_time_in_order(self) -> None:
        self.add("a", "b", "c")
        self.assertEqual((self.started, self.keys()), (["a"], ["b", "c"]))
        self.end()
        self.end(1)
        self.assertEqual(self.started, ["a", "b", "c"])
        self.assertEqual([(i.key, i.state) for i in self.queue.finished], [("b", "failed"), ("a", "done")])

    def test_a_blocked_entry_holds_up_nothing_and_keeps_its_place(self) -> None:
        self.blocked = {"a"}
        self.add("a", "b", "c")
        self.assertEqual((self.started, self.keys()), (["b"], ["a", "c"]))
        self.assertEqual([w["blocked"] for w in self.queue.snapshot()["waiting"]], ["waiting", None])
        self.blocked = set()       # the model is unloaded
        self.end()
        self.assertEqual(self.started, ["b", "a"])

    def test_move(self) -> None:
        _, b, c, d = self.add("a", "b", "c", "d")
        self.queue.move(d, b)
        self.assertEqual(self.keys(), ["d", "b", "c"])
        self.queue.move(d, None)
        self.assertEqual(self.keys(), ["b", "c", "d"])
        self.queue.move(c, c)
        self.assertEqual(self.keys(), ["b", "c", "d"])
        with self.assertRaises(LaunchError):
            self.queue.move(99, b)

    def test_cancel_pauses_the_waiting_ones(self) -> None:
        a, b = self.add("a", "b")
        self.queue.cancel(a)
        deadline = time.monotonic() + 5
        while self.launcher.run and time.monotonic() < deadline:
            time.sleep(0.01)
        self.queue.tick()
        self.assertEqual((self.started, self.queue.waiting[0].held, self.queue.finished[0].state), (["a"], True, "cancelled"))
        self.queue.pause(False)
        self.assertEqual(self.started, ["a", "b"])
        self.queue.cancel(b)
        self.assertFalse(self.queue.snapshot()["paused"])

    def pause_running(self, item_id: int) -> None:
        self.queue.hold(item_id, True)
        deadline = time.monotonic() + 5
        while self.launcher.run and time.monotonic() < deadline:
            time.sleep(0.01)
        self.queue.tick()

    def test_pausing_the_running_one_starts_the_next(self) -> None:
        a, b, _ = self.add("a", "b", "c")
        self.pause_running(a)
        self.assertEqual((self.started, self.keys()), (["a", "b"], ["a", "c"]))
        self.assertEqual([(w["held"], w["state"]) for w in self.queue.snapshot()["waiting"]], [(True, "queued"), (False, "queued")])
        self.end()
        self.end()                                   # the paused one is passed over
        self.assertEqual((self.started, self.keys()), (["a", "b", "c"], ["a"]))
        self.queue.hold(a, False)
        self.assertEqual(self.started, ["a", "b", "c", "a"])
        self.assertEqual(self.queue.finished[0].key, "c")

    def test_held_back_stops_the_running_one_and_goes_on_by_itself(self) -> None:
        self.add("a", "b")
        self.held_back, self.blocked = "waiting: later", {"a", "b"}        # the window ends
        self.queue.tick()
        deadline = time.monotonic() + 5
        while self.launcher.run and time.monotonic() < deadline:
            time.sleep(0.01)
        self.queue.tick()
        self.assertEqual((self.started, self.keys(), self.queue.running), (["a"], ["a", "b"], None))
        self.assertEqual([w["held"] for w in self.queue.snapshot()["waiting"]], [False, False])   # waiting, not paused
        self.held_back, self.blocked = None, set()
        self.queue.tick()
        self.assertEqual(self.started, ["a", "a"])

    def test_cancel_and_delete(self) -> None:
        a, _, c = self.add("a", "b", "c")
        self.queue.cancel(a, discard=True)
        self.assertEqual(self.discarded, [])          # not while its setup may still write
        self.wait_for_the_end()
        self.assertEqual(self.discarded, ["a"])
        self.queue.remove(c)
        self.assertEqual(self.discarded, ["a"])
        self.queue.pause(False)
        b = self.queue.running.id
        self.launcher.cancel_install = lambda: None
        self.queue.cancel(b, discard=True)
        self.end()                                    # done before the signal came: it stays
        self.assertEqual((self.discarded, self.queue.finished[0].state), (["a"], "done"))

    def test_a_paused_entry_alone(self) -> None:
        a, = self.add("a")
        self.pause_running(a)
        self.assertEqual((self.queue.running, self.keys()), (None, ["a"]))
        self.add("b")                                 # a new one starts beside it
        self.assertEqual(self.started, ["a", "b"])

    def test_a_run_that_ends_before_the_pause(self) -> None:
        a, = self.add("a")
        self.launcher.cancel_install = lambda: None
        self.queue.hold(a, True)
        self.end()
        self.assertEqual((self.queue.finished[0].state, self.keys()), ("done", []))

    def wait_for_the_end(self) -> None:
        deadline = time.monotonic() + 5
        while self.launcher.run and time.monotonic() < deadline:
            time.sleep(0.01)
        self.queue.tick()

    def test_pause_and_continue_everything_keeps_the_order(self) -> None:
        a, b, c = self.add("a", "b", "c")
        self.queue.pause(True)
        self.wait_for_the_end()
        self.assertEqual((self.started, self.queue.running, self.keys()), (["a"], None, ["a", "b", "c"]))
        self.assertTrue(all(i.held for i in self.queue.waiting) and self.queue.snapshot()["paused"])
        self.queue.hold(b, False)                     # one alone; the others stay paused
        self.assertEqual((self.started, self.keys()), (["a", "b"], ["a", "c"]))
        self.queue.pause(True)
        self.wait_for_the_end()
        self.assertEqual(self.keys(), ["b", "a", "c"])
        self.queue.pause(False)
        self.assertEqual((self.started, self.keys()), (["a", "b", "b"], ["a", "c"]))
        self.assertFalse(any(i.held for i in [self.queue.running, *self.queue.waiting]))

    def test_continued_before_the_pause_took_hold(self) -> None:
        self.launcher.cancel_install = lambda: None
        self.add("a", "b")
        self.queue.pause(True)
        self.queue.pause(False)
        FakeLauncher.cancel_install(self.launcher)
        self.queue.tick()
        self.assertEqual((self.started, self.queue.running.key, self.keys()), (["a", "a"], "a", ["b"]))

    def test_no_room_waits_for_the_person(self) -> None:
        self.full = {"a"}
        a, _ = self.add("a", "b")
        self.assertEqual((self.started, self.keys()), (["b"], ["a"]))        # it holds up nothing
        self.assertEqual(self.queue.snapshot()["waiting"][0]["no_room"], "full")
        with self.assertRaisesRegex(LaunchError, "full"):
            self.queue.hold(a, False)
        self.full = set()
        self.end()
        self.assertEqual((self.started, self.keys()), (["b"], ["a"]))        # room again: still not by itself
        self.assertEqual([self.queue.snapshot()["waiting"][0][k] for k in ("held", "no_room")], [True, None])
        self.queue.hold(a, False)
        self.assertEqual(self.started, ["b", "a"])

    def test_the_disk_fills_up_before_its_turn(self) -> None:
        self.add("a", "b", "c")
        self.full = {"b"}
        self.end()
        self.assertEqual((self.started, self.keys()), (["a", "c"], ["b"]))
        self.queue.pause(False)                       # "Continue queue" does not force it
        self.assertTrue(self.queue.waiting[0].held)

    def test_nothing_starts_during_a_load(self) -> None:
        self.launcher.loading = True
        self.add("a")
        self.assertEqual(self.started, [])
        self.launcher.loading = False
        self.queue.tick()
        self.assertEqual(self.started, ["a"])

    def test_an_entry_that_cannot_start(self) -> None:
        self.refuse = {"a": mc.ConfigError("no room"), "b": LaunchError("a load came first")}
        self.add("a", "b")
        self.assertEqual((self.queue.finished[0].error, self.keys()), ("tagged a: no room", ["b"]))

    def test_the_same_thing_only_once(self) -> None:
        self.add("a", "b")
        for key in ("a", "b"):
            with self.assertRaisesRegex(LaunchError, "already"):
                self.add(key)
        self.end()
        self.add("a")
        self.assertEqual(self.queue.finished, [])   # its old result goes

    def test_renamed_and_deleted_configs(self) -> None:
        self.add("a", "b", "c")
        self.queue.rename_config("b", "x")
        self.queue.forget_config("c")
        self.assertEqual([(i.key, i.label) for i in self.queue.waiting], [("x", "x")])


class SetupFlagsTest(unittest.TestCase):
    def flags(self, **values) -> list[str]:
        return mc.setup_flags(mc.from_dict(values, (Path("/models"),)))

    def test_flash_next(self) -> None:
        self.assertEqual(self.flags(model="IQ1_M", family="coder", context="128k", kv="int8", vision="on", drafting="dflash2", gpu_roles="0=main,1=helper"),
                         ["--family", "coder", "--model", "IQ1_M", "--context", "131072", "--vision", "yes", "--kv", "int8", "--drafter", "dflash2",
                          "--experimental-speed-projection", "off", "--gpu-roles", "0=main,1=helper"])
        self.assertIn("gpu", self.flags(model="Q2_0", family="qwen", vision="gpu"))

    def test_native_families(self) -> None:
        self.assertEqual(self.flags(model="SQ-10", family="inkling-2-mini", vision="off", mtp="off"),
                         ["--family", "inkling-2-mini", "--model", "SQ-10", "--context", "32768", "--vision", "no", "--drafter", "off"])
        qwen4 = self.flags(model="Compact", family="qwen4-35b-a3b", context="1m", vision="on", mtp="on", ple="q4", loop="on")
        self.assertEqual(qwen4[4:8], ["--context", "1048576", "--vision", "yes"])
        self.assertEqual(qwen4[-6:], ["--mtp", "on", "--ple", "q4", "--loop", "on"])
        self.assertEqual(self.flags(model="GSQ-RCO-IQ1_S", family="deepseek41", vision="on")[-2:], ["--vision", "yes"])


class ApiTest(test_web.WebTest):
    """The queue through the HTTP API, with Strata's setup played by the fake CLI."""

    def app_with_model(self) -> Path:
        models = Path(self._tmp.name) / "Strata-data" / "models"
        folder = models / "qwen36-UD-Q4_K_XL"
        folder.mkdir(parents=True)
        self.app.strata_models_dir = models
        files = [{"name": "qwen36-UD-Q4_K_XL/m.gguf", "bytes": 1000, "vision": False}]
        rows = [{"family": f, "model": "UD-Q4_K_XL", "folder": "qwen36-UD-Q4_K_XL", "download_gb": 0.1, "download_files": files} for f in ("qwen36", "ornith")]
        self.app._catalog_cache.get = lambda fresh=False: {"rows": rows, "contexts": [], "error": None}
        self.app.launcher._python, self.app.launcher._setup_py = Path(sys.executable), test_web.FAKE
        for name, family in (("one", "qwen36"), ("two", "ornith")):
            self.assertEqual(self.call("POST", f"/api/models/{name}", {"model": "UD-Q4_K_XL", "family": family})[0], 200)
        return folder

    def settle(self) -> dict:
        deadline = time.monotonic() + 10
        while self.app.downloads.running and time.monotonic() < deadline:
            self.app.downloads.tick()
            time.sleep(0.02)
        return self.call("GET", "/api/status")[1]["downloads"]

    def test_download_without_a_start(self) -> None:
        folder = self.app_with_model()
        self.assertEqual(self.app.models()["configs"][0]["download"], {"bytes": 1000, "begun": False, "no_room": None})
        (folder / "m.gguf.part").write_bytes(b"x" * 1000)
        (folder / "m.gguf.part.chunks").write_text('{"v": 1, "total": 1000, "chunk": 100, "done": [[0, 3]]}')
        self.assertTrue(self.app.models()["configs"][0]["download"]["begun"])
        entry = lambda: self.call("GET", "/api/model-files")[1]["strata"][0]  # noqa: E731
        self.assertTrue(entry()["unfinished"])
        self.assertLess(entry()["size_bytes"], 400)     # 300 of 1000 bytes and the piece list, not the file's length
        (folder / "m.gguf.part").unlink()
        (folder / "m.gguf.part.chunks").unlink()
        self.assertTrue(entry()["unfinished"])      # cancelled between two files
        self.app.launcher._env["FAKE_INSTALL_SECONDS"] = "0.5"
        self.assertEqual(self.call("POST", "/api/downloads/add", {"config": "one"})[0], 200)
        self.assertEqual(self.call("POST", "/api/downloads/add", {"config": "one"})[0], 409)
        self.assertEqual(self.call("POST", "/api/downloads/add", {"config": "two"})[0], 200)
        state = self.call("GET", "/api/status")[1]
        self.assertEqual((state["downloads"]["running"]["label"], state["downloads"]["running"]["count"]["total_bytes"]), ("one", 1000))
        self.assertEqual((state["downloads"]["waiting"][0]["label"], state["update_run"]["label"]), ("two", None))
        self.assertEqual(self.call("POST", "/api/models/two/load", {})[0], 409)      # a load waits for the running one
        done = self.settle()
        self.assertEqual([i["state"] for i in done["finished"]], ["done", "done"])
        self.assertIsNone(self.app.launcher.active)
        (folder / "m.gguf").write_bytes(b"x")
        self.assertFalse(entry()["unfinished"])
        self.assertIsNone(self.app.models()["configs"][0]["download"])
        self.assertEqual(self.call("POST", "/api/downloads/add", {"config": "one"})[0], 400)

    def family_app(self, *configs: tuple[str, str]) -> Path:
        """A family with one folder: two builds, a picture reader and a drafter they share."""
        models = Path(self._tmp.name) / "Strata-data" / "models"
        folder = models / "inkling-2-mini"
        folder.mkdir(parents=True)
        self.app.strata_models_dir = models
        shared = [{"name": "I-Vision.strata", "bytes": 50}, {"name": "dflash2.safetensors", "bytes": 20}]
        rows = [{"family": "inkling-2-mini", "model": m, "folder": "inkling-2-mini", "native": "inkling", "download_gb": 0.1,
                 "files": [{"name": f"I-{m}.strata", "bytes": 1000}, *shared]} for m in ("SQ-10", "SQ-15")]
        self.app._catalog_cache.get = lambda fresh=False: {"rows": rows, "contexts": [], "error": None}
        self.app.launcher._python, self.app.launcher._setup_py = Path(sys.executable), test_web.FAKE
        self.app.launcher._env["FAKE_INSTALL_SECONDS"] = "30"
        for name, model in configs:
            self.assertEqual(self.call("POST", f"/api/models/{name}", {"model": model, "family": "inkling-2-mini", "kv": "fp16", "vision": "on"})[0], 200)
        return folder

    def cancel(self, folder: Path, *arrives: str, discard: bool = True) -> tuple[list[str], dict]:
        """Download "one", let these files arrive meanwhile, cancel. The names left in the folder, and the entry."""
        self.assertEqual(self.call("POST", "/api/downloads/add", {"config": "one"})[0], 200)
        for name in arrives:
            (folder / name).write_bytes(b"x" * 10)
        item = self.app.downloads.running
        self.assertEqual(self.call("POST", "/api/downloads/cancel", {"id": item.id, "discard": discard})[0], 200)
        done = self.settle()["finished"][0]
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else [], done

    HALF = ("I-SQ-10.strata.part", "I-SQ-10.strata.part.chunks", "I-Vision.strata", "I-Vision.strata.done")

    def test_cancel_keeps_the_pieces(self) -> None:
        folder = self.family_app(("one", "SQ-10"))
        left, item = self.cancel(folder, *self.HALF, discard=False)
        self.assertEqual((left, item["state"], item["freed"]), (sorted(self.HALF), "cancelled", None))

    def test_cancel_deletes_what_nobody_else_uses(self) -> None:
        folder = self.family_app(("one", "SQ-10"))
        left, item = self.cancel(folder, *self.HALF)
        self.assertEqual((left, item["error"]), ([], None))
        self.assertGreater(item["freed"], 0)

    def test_cancel_leaves_other_builds_alone(self) -> None:
        folder = self.family_app(("one", "SQ-10"))
        (folder / "I-SQ-15.strata").write_bytes(b"x")                       # on the disk, without a config
        self.assertEqual(self.cancel(folder, *self.HALF)[0], ["I-SQ-15.strata", "I-Vision.strata", "I-Vision.strata.done"])
        (folder / "I-SQ-15.strata").unlink()
        self.call("POST", "/api/models/two", {"model": "SQ-15", "family": "inkling-2-mini", "kv": "fp16", "vision": "on"})
        self.assertEqual(self.cancel(folder, *self.HALF)[0], ["I-Vision.strata", "I-Vision.strata.done"])   # a config wants it

    def test_cancel_leaves_the_option_files_of_other_builds(self) -> None:
        """A drafter all builds can use, and a table that is a file of the cancelled build itself (Muse-Glimmer, Qwen4)."""
        folder = self.family_app(("one", "SQ-10"))
        rows = self.app._catalog_cache.get()["rows"]
        rows[0]["files"].append({"name": "I-SQ-10-2.strata", "bytes": 30})
        for row in rows:   # the drafter is no longer among the files, as with Muse-Glimmer
            row["files"] = [f for f in row["files"] if f["name"] != "dflash2.safetensors"]
            row["option_files"] = {"dflash": {"name": "dflash2.safetensors", "bytes": 20}}
        rows[1]["option_files"]["table"] = {"name": "I-SQ-10-2.strata", "bytes": 30}
        needed = self.app._needed_paths
        self.app._needed_paths = lambda cfg, row: [*needed(cfg, row), folder / "dflash2.safetensors"]   # the config drafts
        arrives = (*self.HALF, "dflash2.safetensors", "I-SQ-10-2.strata")
        self.assertEqual(self.cancel(folder, *arrives)[0], [])                        # nobody else there
        folder.mkdir(exist_ok=True)
        (folder / "I-SQ-15.strata").write_bytes(b"x")
        self.assertEqual(self.cancel(folder, *arrives)[0],
                         ["I-SQ-10-2.strata", "I-SQ-15.strata", "I-Vision.strata", "I-Vision.strata.done", "dflash2.safetensors"])

    def test_cancel_never_deletes_a_model_that_was_there(self) -> None:
        folder = self.family_app(("one", "SQ-10"))
        (folder / "I-SQ-10.strata").write_bytes(b"x")                       # only the picture reader and the drafter are missing
        self.assertEqual(self.cancel(folder, "I-Vision.strata.part")[0], ["I-SQ-10.strata"])

    def test_removing_a_paused_one_deletes_too(self) -> None:
        folder = self.family_app(("one", "SQ-10"))
        self.call("POST", "/api/downloads/add", {"config": "one"})
        (folder / "I-SQ-10.strata.part").write_bytes(b"x")
        item = self.app.downloads.running.id
        self.call("POST", "/api/downloads/hold", {"id": item, "held": True})
        self.settle()
        self.assertTrue(self.app.downloads.snapshot()["waiting"][0]["begun"])
        self.call("POST", "/api/downloads/remove", {"id": item, "discard": True})
        self.assertEqual(list(folder.iterdir()), [])
        # paused, then completed by a normal load: the entry goes, the model stays
        self.call("POST", "/api/downloads/add", {"config": "one"})
        item = self.app.downloads.running.id
        self.call("POST", "/api/downloads/hold", {"id": item, "held": True})
        self.settle()
        for name in ("I-SQ-10.strata", "I-Vision.strata", "dflash2.safetensors"):
            (folder / name).write_bytes(b"x")
        self.call("POST", "/api/downloads/remove", {"id": item, "discard": True})
        self.assertEqual(len(list(folder.iterdir())), 3)

    def test_cancel_deletes_a_folder_of_its_own(self) -> None:
        folder = self.app_with_model()
        self.app._catalog_cache.get()["rows"].pop()                         # the folder belongs to one build
        self.app.launcher._env["FAKE_INSTALL_SECONDS"] = "30"
        self.assertEqual(self.cancel(folder, "m.gguf.part")[0], [])
        self.assertFalse(folder.exists())

    def test_no_room_on_the_disk(self) -> None:
        self.app_with_model()
        self.app._free_bytes = lambda: 4 * 10**9
        self.assertIn("4.0 GB are free", self.app.models()["configs"][0]["download"]["no_room"])
        self.assertEqual(self.call("POST", "/api/downloads/add", {"config": "one"})[0], 200)
        item = self.call("GET", "/api/status")[1]["downloads"]["waiting"][0]
        self.assertTrue(item["held"] and item["no_room"])
        self.assertEqual(self.call("POST", "/api/downloads/hold", {"id": item["id"], "held": False})[0], 409)
        self.app._free_bytes = lambda: 6 * 10**9
        self.assertEqual(self.call("POST", "/api/downloads/hold", {"id": item["id"], "held": False})[0], 200)
        self.assertEqual([i["state"] for i in self.settle()["finished"]], ["done"])

    def test_failed_download_and_retry(self) -> None:
        self.app_with_model()
        self.app.launcher._env["FAKE_INSTALL_RESULT"] = "failed"
        self.call("POST", "/api/downloads/add", {"config": "one"})
        item = self.settle()["finished"][0]
        self.assertEqual((item["state"], item["error"]), ("failed", "Strata error: The download did not check out."))
        del self.app.launcher._env["FAKE_INSTALL_RESULT"]
        self.assertEqual(self.call("POST", "/api/downloads/retry", {"id": item["id"]})[0], 200)
        self.assertEqual([i["state"] for i in self.settle()["finished"]], ["done"])

    def test_waits_only_for_its_own_family(self) -> None:
        self.app_with_model()
        self.app.launcher._active = "one"
        self.app._status_cache.get = lambda fresh=False: {"state": "ready", "active": "one"}
        blocked = lambda kind, family, model="x": self.app._item_blocked(Item(kind, "k", family, model, "l"))  # noqa: E731
        self.assertEqual(blocked("update", "qwen36"), "waiting: unload one first")
        self.assertIsNone(blocked("update", "ornith"))
        self.assertIsNone(blocked("download", "qwen36"))                    # another build of the family
        self.assertIsNotNone(blocked("download", "qwen36", "UD-Q4_K_XL"))
        self.assertEqual(self.app._family_group("swift"), self.app._family_group("coder"))
        entry = {"path": "/x", "name": "x", "kind": "file"}
        self.app._mark_updates = lambda entries: entries[0].update(update={"family": "qwen36", "model": "x"})
        with unittest.mock.patch.object(api.model_files, "listing", lambda *a: {"strata": [dict(entry)]}):
            self.assertTrue(self.app.model_files()["strata"][0]["update"]["waits"])
        self.app._status_cache.get = lambda fresh=False: {"state": "stopped", "active": "one"}
        self.assertIsNone(blocked("update", "qwen36"))


# only this file's tests, not the inherited ones a second time
for _name in [n for n in dir(test_web.WebTest) if n.startswith("test_")]:
    setattr(ApiTest, _name, None)
