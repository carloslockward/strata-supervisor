"""The folders of own GGUF files the UI can offer: one model per sub-folder of /models (Strata's docs/DOCKER.md).

`scan` describes a folder: its shards, whether they are complete, and what the first file's header says. Which
of Strata's models the files are is Strata's call: `identify` asks it (`strata launch --plan --model-path`) and
passes its answer on, its refusal text unchanged (IMPLEMENTATION.md, section 7, "Own GGUF folders").
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from ..core.commands import Runner, first_json
from .gguf import GgufError, read_header
from .state_fixes import forget_hardware

IDENTIFY_TIMEOUT_S = 60.0  # measured about 1 s for an 85 GB folder (0.2.22); Strata reads headers, not the files

SHARD = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.IGNORECASE)


# Files that lie beside a Hy4.1-Flash model (Strata 0.2.43): the picture reader, the DFly2.1 drafter and, beside a model in
# one file (ISTA-DASLab's GSQ-RCO, 0.2.45), the Engram table ("Hy4.1-flash-Engram-BF16.gguf", "ngram.gguf";
# hy4_gguf.is_engram_gguf_name)
HY41_COMPANION = re.compile(r"^(mmproj.*|.*dfly.*|(.*[-_.])?(ngram|engram)([-_.].*)?)\.gguf$", re.IGNORECASE)
HY41_ARCHITECTURE = "hy_v4_flash"


def _is_hy41(path: Path) -> bool:
    try:
        return read_header(path).get("architecture") == HY41_ARCHITECTURE
    except (GgufError, OSError):
        return False


def hy41_first_shard(folder: Path) -> Path | None:
    """The first file of the Hy4.1-Flash model in a folder, beside its picture reader, drafter and Engram table; None for any other
    folder, for a file, and when the folder holds several models."""
    if not folder.is_dir():
        return None
    main = [p for p in _ggufs(folder) if not HY41_COMPANION.match(p.name)]
    first = [p for p in main if (m := SHARD.search(p.name)) is None or int(m.group(1)) == 1]
    return first[0] if len(first) == 1 and _is_hy41(first[0]) else None


def _ggufs(folder: Path) -> list[Path]:
    try:
        return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".gguf" and p.is_file())
    except OSError:
        return []


def describe_folder(folder: Path) -> dict:
    """One folder: its .gguf files, whether the numbered shards are complete, and the header of the first one."""
    files = _ggufs(folder)
    out: dict = {"name": folder.name, "path": str(folder), "files": len(files), "size_bytes": 0,
                 "complete": bool(files), "missing": [], "header": None, "error": None}
    if not files:
        out["error"] = "No .gguf files in this folder. The shards of one model belong directly in it, not in sub-folders."
        return out
    for path in files:
        try:
            out["size_bytes"] += path.stat().st_size
        except OSError:
            pass
    if hy41_first_shard(folder):   # the files beside the model are no second model
        files = [p for p in files if not HY41_COMPANION.match(p.name)]
    shards = [SHARD.search(p.name) for p in files]
    if all(shards):
        totals = {int(m.group(2)) for m in shards}
        have = {int(m.group(1)) for m in shards}
        if len(totals) != 1:
            out["complete"] = False
            out["error"] = "The shards belong to different sets (their '-of-N' differs)."
        else:
            total = totals.pop()
            out["missing"] = [i for i in range(1, total + 1) if i not in have]
            out["complete"] = not out["missing"]
        first = min(files, key=lambda p: int(SHARD.search(p.name).group(1)))
    else:
        if len(files) > 1:
            out["complete"] = False
            out["error"] = "Several .gguf files that are not numbered shards (…-00001-of-00002.gguf): one model per folder."
        first = files[0]
    try:
        out["header"] = read_header(first)
    except (GgufError, OSError) as exc:
        out["error"] = out["error"] or f"{first.name}: {exc}"
    return out


def scan(root: Path, strata_models: Path | None = None) -> dict:
    """Every sub-folder of `root` with its description, loose .gguf files and links that lead nowhere."""
    out: dict = {"root": str(root), "exists": root.is_dir(), "folders": [], "loose_files": [], "broken": [],
                 "strata_architectures": sorted(strata_architectures(strata_models)) if strata_models else []}
    if not out["exists"]:
        return out
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        out["error"] = f"{root} cannot be read: {exc}"
        return out
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_symlink() and not entry.exists():
            out["broken"].append({"name": entry.name, "target": os.readlink(entry)})
        elif entry.is_dir():
            out["folders"].append(describe_folder(entry))
        elif entry.suffix.lower() == ".gguf":
            out["loose_files"].append(entry.name)
    return out


def strata_contexts(models_dir: Path) -> dict[str, int]:
    """Trained context length from the header of each model Strata downloaded: {folder name in lower case: tokens}."""
    out: dict[str, int] = {}
    try:
        folders = [p for p in models_dir.iterdir() if p.is_dir()]
    except OSError:
        return out
    for folder in folders:
        header = describe_folder(folder).get("header") or {}
        if isinstance(header.get("context_length"), int):
            out[folder.name.lower()] = header["context_length"]
    return out


def strata_architectures(models_dir: Path) -> set[str]:
    """Architectures named in the headers of the models Strata downloaded itself (one file per model folder)."""
    found: set[str] = set()
    try:
        folders = [p for p in models_dir.iterdir() if p.is_dir()]
    except OSError:
        return found
    for folder in folders:
        files = _ggufs(folder)
        if not files:
            continue
        try:
            arch = read_header(files[0]).get("architecture")
        except (GgufError, OSError):
            continue
        if isinstance(arch, str):
            found.add(arch)
    return found


def folder_key(folder: Path) -> tuple:
    """Name, size and change time of each .gguf file: a changed folder is asked about again."""
    out = []
    for path in _ggufs(folder):
        try:
            st = path.stat()
        except OSError:
            continue
        out.append((path.name, st.st_size, st.st_mtime_ns))
    return tuple(out)


def identify(strata_bin: Path, folder: Path, runner: Runner) -> dict:
    """Which of Strata's models the files in `folder` are, in Strata's own words.

    Runs `strata launch --plan` with only the folder, no version or family, so Strata picks them (it does, from the
    files; checked with 0.2.22). Changes nothing. Returns {"ok", "family", "model", "title", "message", "code"}:
    ok with family and version when Strata takes the folder, else Strata's message, or ours when its answer
    cannot be read.
    """
    out: dict = {"path": str(folder), "ok": False, "family": None, "model": None, "title": None,
                 "message": None, "code": None}
    forget_hardware()
    code, stdout = runner([str(strata_bin), "launch", "--plan", "--output", "json", "--yes",
                           "--model-path", str(hy41_first_shard(folder) or folder)], IDENTIFY_TIMEOUT_S)
    data = first_json(stdout)
    if not isinstance(data, dict):
        out["code"] = code
        out["message"] = f"Strata could not check this folder (exit code {code})."
        return out
    if data.get("ok") is True:
        model = (data.get("plan") or {}).get("model") or {}
        if isinstance(model, dict) and isinstance(model.get("model"), str) and model["model"]:
            fam = model.get("family")
            out.update(ok=True, family=fam if isinstance(fam, str) else "", model=model["model"],
                       title=model.get("title") if isinstance(model.get("title"), str) else None)
            return out
        out["message"] = "Strata accepted this folder but did not say which model it is."
        return out
    error = data.get("error") or {}
    out["code"] = error.get("code", code) if isinstance(error, dict) else code
    msg = error.get("message") if isinstance(error, dict) else None
    out["message"] = msg if isinstance(msg, str) and msg else f"Strata could not check this folder (exit code {code})."
    return out
