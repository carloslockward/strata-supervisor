"""Tests for the Models page: listing and deleting model files. Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import model_files  # noqa: E402


class ModelFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.data = root / "Strata-data"
        self.own = root / "models"
        (self.data / "models" / "coder-IQ1_M").mkdir(parents=True)
        (self.data / "models" / "coder-IQ1_M" / "a.gguf").write_bytes(b"x" * 100)
        (self.data / "models" / "coder-IQ1_M" / "a.gguf.done").write_text("ok")
        (self.data / "models" / "mmproj.gguf").write_bytes(b"y" * 10)
        (self.data / "models" / "mmproj.gguf.done").write_text("ok")
        (self.data / "packs" / "coder-iq1_m").mkdir(parents=True)
        (self.data / "packs" / "coder-iq1_m" / "pack.bin").write_bytes(b"p" * 7)
        (self.data / "mtp").mkdir()
        (self.own / "mine").mkdir(parents=True)
        (self.own / "mine" / "m.gguf").write_bytes(b"z" * 50)
        os.link(self.own / "mine" / "m.gguf", self.own / "mine" / "second-name.gguf")
        os.symlink("/somewhere/else", self.own / "link")

    def test_listing(self) -> None:
        result = model_files.listing(self.data, self.own)
        strata = {e["name"]: e for e in result["strata"]}
        self.assertEqual(sorted(strata), ["coder-IQ1_M", "mmproj.gguf"])       # .done marks are not listed
        self.assertEqual(strata["coder-IQ1_M"]["size_bytes"], 102)
        self.assertEqual(strata["coder-IQ1_M"]["pack_bytes"], 7)
        own = {e["name"]: e for e in result["own"]}
        self.assertTrue(own["mine"]["hard_linked"])
        self.assertEqual((own["link"]["kind"], own["link"]["link_target"]), ("link", "/somewhere/else"))
        self.assertTrue(result["own_writable"])

    def test_delete_strata_model_takes_its_pack(self) -> None:
        result = model_files.delete(str(self.data / "models" / "coder-IQ1_M"), self.data, self.own)
        self.assertEqual(result["freed_bytes"], 109)
        self.assertFalse((self.data / "models" / "coder-IQ1_M").exists())
        self.assertFalse((self.data / "packs" / "coder-iq1_m").exists())
        self.assertTrue((self.data / "mtp").exists())

    def test_delete_file_takes_its_mark(self) -> None:
        model_files.delete(str(self.data / "models" / "mmproj.gguf"), self.data, self.own)
        self.assertFalse((self.data / "models" / "mmproj.gguf.done").exists())

    def test_prepared_stamp_goes_with_its_file(self) -> None:
        # Strata 0.2.29: setup stamps a file it made (Qwen4's trunk view) with "<file>.prepared.json"
        folder = self.data / "models" / "qwen4-35b-a3b"
        folder.mkdir()
        (folder / "Qwen4-35B-A3B-Compact.strata").write_bytes(b"c" * 5)
        (folder / "trunk40-GSQ-RCO-IQ2_S.gguf").write_bytes(b"t" * 9)
        (folder / "trunk40-GSQ-RCO-IQ2_S.gguf.prepared.json").write_text("{}")
        (folder / "trunk40-UD-IQ3_XXS.gguf.prepared.json").write_text("{}")   # its file deleted by hand
        names = {e["name"]: e for e in model_files.listing(self.data, self.own)["strata"]}
        self.assertEqual(names["qwen4-35b-a3b/trunk40-GSQ-RCO-IQ2_S.gguf"]["kind"], "file")
        self.assertNotIn("qwen4-35b-a3b/trunk40-GSQ-RCO-IQ2_S.gguf.prepared.json", names)
        self.assertEqual(names["qwen4-35b-a3b/trunk40-UD-IQ3_XXS.gguf.prepared.json"]["kind"], "file")  # not a download
        model_files.delete(str(folder / "trunk40-GSQ-RCO-IQ2_S.gguf"), self.data, self.own)
        self.assertFalse((folder / "trunk40-GSQ-RCO-IQ2_S.gguf.prepared.json").exists())

    def test_unfinished_download_is_one_entry(self) -> None:
        folder = self.data / "models" / "inkling-2-mini"
        folder.mkdir()
        (folder / "Inkling-2-Mini-SQ-10.strata").write_bytes(b"s" * 40)
        (folder / "Inkling-2-Mini-SQ-10.strata.done").write_text("ok")
        (folder / "Vision-v2.strata.part").write_bytes(b"v" * 30)
        (folder / "Vision-v2.strata.part.chunks").write_text("{}")
        (folder / "Vision-v2.strata.part.src").write_text("{}")
        strata = {e["name"]: e for e in model_files.listing(self.data, self.own)["strata"]}
        self.assertEqual(sorted(n for n in strata if n.startswith("inkling-2-mini/")),
                         ["inkling-2-mini/Inkling-2-Mini-SQ-10.strata", "inkling-2-mini/Vision-v2.strata"])
        part = strata["inkling-2-mini/Vision-v2.strata"]
        self.assertEqual((part["kind"], part["size_bytes"], len(part["parts"])), ("partial", 34, 3))
        self.assertEqual(strata["inkling-2-mini/Inkling-2-Mini-SQ-10.strata"]["kind"], "file")
        result = model_files.delete(part["path"], self.data, self.own)
        self.assertEqual(result["freed_bytes"], 34)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["Inkling-2-Mini-SQ-10.strata", "Inkling-2-Mini-SQ-10.strata.done"])

    def test_download_in_parts_is_one_entry(self) -> None:
        # Ling-3.2-Air (Strata 0.2.25): parts fetched one after the other, then joined into <file>.joining.
        folder = self.data / "models" / "ling-3.2-air"
        folder.mkdir()
        (folder / "Ling-3.2-Air-MTP.strata").write_bytes(b"m" * 8)
        (folder / "Ling-3.2-Air-MTP.strata.done").write_text("ok")
        name = "Ling-3.2-Air-SQ-96.strata"
        (folder / f"{name}.part-01").write_bytes(b"a" * 20)
        (folder / f"{name}.part-02.part").write_bytes(b"b" * 10)
        (folder / f"{name}.part-02.part.chunks").write_text("{}")
        (folder / f"{name}.part-02.part.src").write_text("{}")
        (folder / f"{name}.joining").write_bytes(b"j" * 6)
        strata = {e["name"]: e for e in model_files.listing(self.data, self.own)["strata"]}
        self.assertEqual(sorted(n for n in strata if n.startswith("ling-3.2-air/")),
                         ["ling-3.2-air/Ling-3.2-Air-MTP.strata", f"ling-3.2-air/{name}"])
        part = strata[f"ling-3.2-air/{name}"]
        self.assertEqual((part["kind"], part["path"], len(part["parts"])), ("partial", str(folder / name), 5))
        self.assertEqual(part["size_bytes"], 40)
        # The next part starts: the entry keeps its path, so a delete clicked before the refresh still finds it.
        (folder / f"{name}.part-02.part").rename(folder / f"{name}.part-02")
        (folder / f"{name}.part-03.part").write_bytes(b"c" * 3)
        result = model_files.delete(part["path"], self.data, self.own)
        self.assertEqual(result["freed_bytes"], 20 + 10 + 4 + 6 + 3)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["Ling-3.2-Air-MTP.strata", "Ling-3.2-Air-MTP.strata.done"])

    def test_unfinished_loose_file_is_listed(self) -> None:
        (self.data / "models" / "other.gguf.part").write_bytes(b"o" * 5)
        strata = {e["name"]: e for e in model_files.listing(self.data, self.own)["strata"]}
        self.assertEqual(strata["other.gguf"]["kind"], "partial")

    def test_link_only_the_link_and_hard_links_free_nothing(self) -> None:
        self.assertEqual(model_files.delete(str(self.own / "link"), self.data, self.own)["freed_bytes"], 0)
        self.assertFalse(os.path.lexists(self.own / "link"))
        self.assertEqual(model_files.delete(str(self.own / "mine"), self.data, self.own)["freed_bytes"], 0)

    def test_only_listed_entries(self) -> None:
        for bad in (str(self.data / "mtp"), str(self.data / "packs" / "coder-iq1_m"), "/etc", str(self.own / "mine" / "m.gguf"), ""):
            with self.assertRaises(model_files.FileError):
                model_files.delete(bad, self.data, self.own)
        self.assertTrue((self.data / "mtp").exists())

    def test_read_only_own_folder(self) -> None:
        self.own.chmod(0o555)
        self.addCleanup(self.own.chmod, 0o755)
        if os.access(self.own, os.W_OK):
            self.skipTest("running as root, the folder stays writable")
        with self.assertRaises(model_files.FileError):
            model_files.delete(str(self.own / "mine"), self.data, self.own)


class TierUpdateMarkTest(unittest.TestCase):
    """Strata 0.2.30: a Qwen4 Compact still on the v2 file gets the update arrow on its own file (same name as v3)."""

    def test_v2_file_is_marked_for_strata_models_update(self) -> None:
        from types import SimpleNamespace
        from strata_webui.web.api import AppState
        rows = [{"family": "qwen4-35b-a3b", "model": "Compact", "folder": "qwen4-35b-a3b", "installed": True, "update": True,
                 "tier_update": {"file": "Qwen4-35B-A3B-Compact.strata", "new_bytes": 15_262_613_504,
                                 "hint": "v3 may run slower on this PC."}, "old_files": [], "files": []}]
        stub = SimpleNamespace(_catalog_cache=SimpleNamespace(get=lambda: {"rows": rows}))
        entries = [{"name": "qwen4-35b-a3b/Qwen4-35B-A3B-Compact.strata", "kind": "file"},
                   {"name": "qwen4-35b-a3b/Qwen4-35B-A3B-PLE-Q4.gguf", "kind": "file"}]
        AppState._mark_updates(stub, entries)
        up = entries[0]["update"]
        self.assertEqual((up["family"], up["model"], up["tier"]), ("qwen4-35b-a3b", "Compact", True))
        self.assertTrue(up["strata"].startswith("Strata info: Update available: v3 (15.3 GB)."))
        self.assertTrue(up["strata"].endswith(" v3 may run slower on this PC."))
        self.assertIn("strata models update", up["supervisor"])
        self.assertNotIn("update", entries[1])


class RouteMoveMarkTest(unittest.TestCase):
    """Strata 0.2.33: a Qwen4 .strata build still on strata-q4-lite (AMD) gets the button on its own file; a newer v3
    file comes first, and Strata's note is passed on when the move cannot start."""

    def mark(self, rows):
        from types import SimpleNamespace
        from strata_webui.web.api import AppState
        stub = SimpleNamespace(_catalog_cache=SimpleNamespace(get=lambda: {"rows": rows}))
        entries = [{"name": "qwen4-35b-a3b/Qwen4-35B-A3B-Compact.strata", "kind": "file"},
                   {"name": "qwen4-35b-a3b/Qwen4-35B-A3B-PLE-Q4.gguf", "kind": "file"}]
        AppState._mark_updates(stub, entries)
        return entries

    def row(self, **extra):
        return {"family": "qwen4-35b-a3b", "model": "Compact", "folder": "qwen4-35b-a3b", "installed": True, "update": False,
                "old_files": [], "files": [], "route_move": {"file": "Qwen4-35B-A3B-Compact.strata", "minutes": 2, "need_gb": 9.7,
                                                            "free_gb": 476.5, "ok": True, "note": None, "pictures_dropped": False}, **extra}

    def test_move_is_marked(self) -> None:
        entries = self.mark([self.row()])
        up = entries[0]["update"]
        self.assertEqual((up["model"], up["move"], up["ok"], up["strata"]), ("Compact", True, True, None))
        self.assertIn("about 2 min, 9.7 GB of disk", up["supervisor"])
        self.assertIn("strata models move-to-main", up["supervisor"])
        self.assertNotIn("update", entries[1])

    def test_note_when_it_cannot_start(self) -> None:
        note = "The faster engine needs 15 GB of free disk space once, and 3 GB is free on /data."
        row = self.row()
        row["route_move"] = {**row["route_move"], "ok": False, "note": note}
        up = self.mark([row])[0]["update"]
        self.assertFalse(up["ok"])
        self.assertEqual(up["strata"], "Strata info: " + note)

    def test_v3_update_first(self) -> None:
        row = self.row(update=True, tier_update={"file": "Qwen4-35B-A3B-Compact.strata", "new_bytes": 15_262_613_504, "hint": None})
        up = self.mark([row])[0]["update"]
        self.assertTrue(up["tier"])
        self.assertNotIn("move", up)


if __name__ == "__main__":
    unittest.main()
