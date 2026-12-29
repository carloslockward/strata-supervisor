"""Tests for reading GGUF headers and listing the folders under /models. Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import model_config as mc  # noqa: E402
from strata_webui.strata import gguf, own_models  # noqa: E402


def _string(text: str) -> bytes:
    data = text.encode()
    return struct.pack("<Q", len(data)) + data


def write_gguf(path: Path, meta: dict, version: int = 3) -> None:
    """A minimal GGUF v3 header: strings, u32 values and one string array (like the tokenizer's), no tensors."""
    body = b""
    for key, value in meta.items():
        body += _string(key)
        if isinstance(value, str):
            body += struct.pack("<I", 8) + _string(value)
        elif isinstance(value, list):
            body += struct.pack("<I", 9) + struct.pack("<IQ", 8, len(value)) + b"".join(_string(v) for v in value)
        else:
            body += struct.pack("<I", 4) + struct.pack("<I", value)
    path.write_bytes(b"GGUF" + struct.pack("<I", version) + struct.pack("<QQ", 0, len(meta)) + body + b"\0" * 64)


CODER = {"general.architecture": "qwen4exp", "general.name": "Qwen3.8-Flash-Next GSQ-RCO Coder",
         "tokenizer.ggml.tokens": ["a", "b", "c"], "general.file_type": 31, "qwen4exp.context_length": 262144,
         "general.repo_url": "https://huggingface.co/ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-Coder-GGUF"}


class GgufTest(unittest.TestCase):
    def test_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.gguf"
            write_gguf(path, CODER)
            header = gguf.read_header(path)
        self.assertEqual(header["architecture"], "qwen4exp")
        self.assertEqual(header["name"], "Qwen3.8-Flash-Next GSQ-RCO Coder")
        self.assertEqual((header["file_type"], header["file_type_name"]), (31, "IQ1_M"))
        self.assertEqual(header["context_length"], 262144)

    def test_not_gguf_and_cut_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.gguf"
            path.write_bytes(b"GGML" + b"\0" * 20)
            with self.assertRaises(gguf.GgufError):
                gguf.read_header(path)
            write_gguf(path, CODER)
            path.write_bytes(path.read_bytes()[:40])
            with self.assertRaises(gguf.GgufError):
                gguf.read_header(path)


class OwnModelsTest(unittest.TestCase):
    def test_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "models"
            (root / "coder").mkdir(parents=True)
            write_gguf(root / "coder" / "anything-00001-of-00002.gguf", CODER)
            (root / "coder" / "anything-00002-of-00002.gguf").write_bytes(b"x" * 10)
            (root / "half").mkdir()
            write_gguf(root / "half" / "m-00001-of-00003.gguf", CODER)
            (root / "empty").mkdir()
            (root / "loose.gguf").write_bytes(b"GGUF")
            os.symlink("../nowhere", root / "link")
            strata = Path(tmp) / "strata-models"
            (strata / "coder-IQ1_M").mkdir(parents=True)
            write_gguf(strata / "coder-IQ1_M" / "a.gguf", CODER)
            result = own_models.scan(root, strata)
        folders = {f["name"]: f for f in result["folders"]}
        self.assertEqual(sorted(folders), ["coder", "empty", "half"])
        self.assertTrue(folders["coder"]["complete"])
        self.assertEqual(folders["coder"]["files"], 2)
        self.assertEqual(folders["coder"]["header"]["architecture"], "qwen4exp")
        self.assertEqual((folders["half"]["complete"], folders["half"]["missing"]), (False, [2, 3]))
        self.assertIn("No .gguf files", folders["empty"]["error"])
        self.assertEqual(result["loose_files"], ["loose.gguf"])
        self.assertEqual(result["broken"], [{"name": "link", "target": "../nowhere"}])
        self.assertEqual(result["strata_architectures"], ["qwen4exp"])

    def test_hy41_folder_with_its_reader_and_drafter(self) -> None:
        # Hy4.1-Flash (Strata 0.2.43): the picture reader and the DFly2.1 drafter beside the shards are no second model,
        # and Strata is asked with the first shard, because it counts the drafter as a model in a folder
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "hy"
            folder.mkdir()
            first = folder / "Hy4.1-flash-IQ2_CH-00001-of-00002.gguf"
            write_gguf(first, {"general.architecture": "hy_v4_flash", "hy_v4_flash.context_length": 262144})
            write_gguf(folder / "Hy4.1-flash-IQ2_CH-00002-of-00002.gguf", {})
            write_gguf(folder / "Hy4.1-flash-DFly2.1-Q8_0.gguf", {"general.architecture": "hy_v4_next_dfly"})
            write_gguf(folder / "mmproj-Hy4.1-flash-bf16.gguf", {"general.architecture": "clip"})
            found = own_models.describe_folder(folder)
            self.assertEqual((found["error"], found["complete"], found["files"]), (None, True, 4))
            self.assertEqual(found["header"]["context_length"], 262144)
            asked = []
            own_models.identify(Path("/strata"), folder, lambda args, _t: (asked.append(args), (0, "{}"))[1])
            self.assertEqual(asked[0][-1], str(first))
            cfg = mc.from_dict({"model": "IQ2_CH", "family": "hy4-flash", "model_path": str(folder)}, (Path(tmp),))
            flags = mc.to_flags(cfg)
            self.assertEqual(flags[flags.index("--model-path") + 1], str(first.resolve()))
            # GSQ-RCO (0.2.45): one model file with its Engram table beside it, under either of its names
            for engram in ("ngram.gguf", "Hy4.1-flash-Engram-BF16.gguf"):
                gsq = Path(tmp) / engram
                gsq.mkdir()
                trunk = gsq / "Hy4.1-flash-GSQ-RCO-IQ2_XXS.gguf"
                write_gguf(trunk, {"general.architecture": "hy_v4_flash"})
                for name in (engram, "dfly-Hy4.1-flash-Q8_0.gguf", "mmproj-Hy4.1-flash-Q8_0.gguf"):
                    write_gguf(gsq / name, {"general.architecture": "hy_v4_flash"})
                self.assertEqual(own_models.hy41_first_shard(gsq), trunk)
                self.assertEqual([own_models.describe_folder(gsq)[k] for k in ("error", "complete")], [None, True])
            # another family's folder with two models is still refused
            other = Path(tmp) / "two"
            other.mkdir()
            write_gguf(other / "a.gguf", CODER)
            write_gguf(other / "mmproj-a.gguf", {"general.architecture": "clip"})
            self.assertIn("Several .gguf files", own_models.describe_folder(other)["error"])
            self.assertIsNone(own_models.hy41_first_shard(other))

    def test_missing_root(self) -> None:
        result = own_models.scan(Path("/nonexistent/models"))
        self.assertEqual((result["exists"], result["folders"]), (False, []))


if __name__ == "__main__":
    unittest.main()
