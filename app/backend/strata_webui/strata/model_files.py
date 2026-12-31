"""The model files on disk, for the Models page: Strata's downloads and the own GGUF folders, with size and delete.

Strata's downloads live in /data/Strata-data/models/<folder> (one folder per version, plus loose files such as the
picture reader's mmproj), its prepared data for a version in /data/Strata-data/packs/<folder in lower case>
(strata_control/models_move.py: "models/<tag>", "packs/<tag>"). Deleting a Strata model removes both; the shared
draft layer (mtp) stays. Families with an engine program of their own (Hy4-Flash, Inkling-2-Mini, Strata 0.2.18 and
later) keep every build in one folder, models/<family>, and builds share files there (Hy4-Flash's Engram file, the
picture reader, Inkling-2-Mini's drafter dflash2.safetensors, Strata 0.2.23), so such a folder is listed file by file: one build
can go while the others and the shared files stay. Files an older Strata wrote stay there (Inkling-2-Mini's 0.2.22 picture
reader and SQ-20, still used; its old drafters mtp.safetensors and the DSpark GGUF, no longer used); the Models page tells them apart.
An unfinished download (<file>.part with .part.chunks and .part.src, or the parts of a file fetched in pieces) is one
entry of kind "partial" under the name of the file it becomes, deleted as a whole. The page groups the files of such a family folder by build (js/pages/model-files.js).
Own GGUF files are the folders in /models. Strata has no delete command, so this module deletes, but only an entry
it listed itself, never a path from outside, and never while a model runs.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from .model_config import NATIVE_FAMILIES


# What Strata's own model list says next to a build that has a newer file (strata_cli/launch/screens.py, Strata 0.2.24;
# `update_available`, inkling_family.has_newer_file). Strata has it only in its terminal screens, so it is copied here;
# check it after every Strata update (IMPLEMENTATION.md, section 15).
STRATA_UPDATE_TEXT = "A newer file of this model is available (re-run setup for it); the one you have keeps working and is not deleted."
SUPERVISOR_UPDATE_TEXT = "Update will re-run the setup for it."
# The same for a Qwen4-35B-A3B Compact or Balanced still on the .strata v2 file (screens.py, Strata 0.2.31,
# `if r.update and r.family == "qwen4-35b-a3b"`), without the Terminal's "Press u to update."; {gb} is the v3 file's
# size. Strata adds its hint for AMD and Intel ("v3 may run slower on this PC.") after it.
STRATA_TIER_UPDATE_TEXT = ("Update available: v3 ({gb} GB). The v2 file you have keeps working until the new one is "
                           "downloaded and checked; it is deleted last.")
SUPERVISOR_TIER_UPDATE_TEXT = "Update runs Strata's command strata models update for it."
# Our own words for an Unsloth GGUF of Qwen4-35B-A3B whose maker has published a newer file (Strata 0.2.46, "Dynamic
# v3.5"): Strata downloads the newer one for a new install, but says nothing about an older one on the disk.
REVISION_UPDATE_TEXT = ("Update available: Unsloth has published a newer file of this model ({gb} GB). The one you have keeps "
                        "working. If you update, the new file is downloaded and checked, then the old one is deleted. If anything "
                        "goes wrong before that, the old one stays.")


# The old file while its update runs (set_aside()): "<file>.before-update", its mark "<file>.before-update.done"
ASIDE_SUFFIX = ".before-update"
_SHA256_MARK = re.compile(r"\bsha256 ([0-9a-f]{64})\b")


class FileError(ValueError):
    """A delete that is refused, with a message for the UI."""


def _size(path: Path) -> tuple[int, bool]:
    """Bytes of a file or folder (links not followed) and whether any file has a second name (a hard link)."""
    total, shared = 0, False
    try:
        if path.is_symlink() or path.is_file():
            st = path.lstat()
            return st.st_size, (not path.is_symlink() and st.st_nlink > 1)
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    st = os.lstat(os.path.join(root, name))
                except OSError:
                    continue
                total += st.st_size
                shared = shared or st.st_nlink > 1
    except OSError:
        pass
    return total, shared


def folder_bytes(path: Path) -> int:
    """Bytes of all files in a folder, unfinished downloads (.part) included."""
    return _size(path)[0]


def part_bytes(part: Path) -> int:
    """Bytes downloaded so far into an unfinished file (`<file>.part`).

    Strata fetches a big file in pieces over several connections and writes each at its own offset, so the .part file
    soon has its full length (after a resumed download at once) and its size says nothing. The finished pieces are in
    `<file>.part.chunks`, `{"v": 1, "total": bytes, "chunk": bytes per piece, "done": [[first, end), ...]}` (setup.py
    `_save_pieces()`, written every 5 s; Strata 0.2.29). Strata's own internal format: check it at every Strata
    update (IMPLEMENTATION.md, section 15). Without that file, or one this code cannot read, the size counts (a file
    fetched in one stream grows from the start).
    """
    size = _size(part)[0]
    try:
        data = json.loads(part.with_name(part.name + ".chunks").read_text(encoding="utf-8"))
        total, chunk = int(data["total"]), int(data["chunk"])
        if data.get("v") != 1 or total <= 0 or chunk <= 0:
            return size
        pieces = -(-total // chunk)
        done = {i for a, b in data["done"] for i in range(max(0, int(a)), min(int(b), pieces))}
    except (OSError, ValueError, TypeError, KeyError):
        return size
    return min(sum(min((i + 1) * chunk, total) - i * chunk for i in done), size)


def files_bytes(folder: Path, names: list[str]) -> int:
    """Bytes of the named files in a folder, counting what is downloaded so far.

    A whole file counts as it is. Before that: its unfinished download (`<name>.part`, its finished pieces:
    part_bytes()), or for a file Strata fetches in parts (Ling-3.2-Air, Strata 0.2.25: `<name>.part-01`,
    `<name>.part-02.part`, …) the parts, joined one after the other into `<name>.joining`. That file is a copy on the
    disk, not more download, so it counts only where it is bigger than the finished parts (a part already joined may
    be gone).
    """
    children = {p.name: p for p in _children(folder) if p.is_file()}
    total = 0
    for name in names:
        if name in children:
            total += _size(children[name])[0]
            continue
        finished = running = 0
        for other, path in children.items():
            rest = other[len(name):] if other.startswith(name + ".") else None
            if rest is None or rest.endswith((".done", ".chunks", ".src")):
                continue
            if rest.startswith(".part-") and rest.endswith(".part"):
                running += part_bytes(path)
            elif rest.startswith(".part-"):
                finished += _size(path)[0]
            elif rest == ".part":
                running += part_bytes(path)
        joining = _size(children[name + ".joining"])[0] if name + ".joining" in children else 0
        total += max(finished, joining) + running
    return total


WRITING_WINDOW_S = 60.0


def being_written(folder: Path, names: list[str], now: float | None = None) -> bool:
    """Is one of these files being downloaded right now: an unfinished piece of it (`<name>.part`, `<name>.part-01`, …)
    was written in the last minute. Says so also while Strata's progress line talks about something else."""
    now = time.time() if now is None else now
    for path in _children(folder):
        if any(path.name.startswith(n + ".part") for n in names) and not path.name.endswith((".chunks", ".src", ".done")):
            try:
                if now - path.stat().st_mtime <= WRITING_WINDOW_S:
                    return True
            except OSError:
                continue
    return False


def _mark_of(path: Path) -> Path:
    return path.with_name(path.name + ".done")


def _marked_sha256(path: Path) -> str | None:
    """The SHA-256 Strata wrote into a file's finish mark after checking it; None without one."""
    try:
        found = _SHA256_MARK.search(_mark_of(path).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    return found.group(1) if found else None


def older_revision(path: Path, pins: list) -> bool:
    """Is this file an earlier published one than pins[0] ([bytes, SHA-256], the one Strata downloads now)? By Strata's
    finish mark, for some builds have the same size in both; without a SHA-256 in the mark by the size. Only a file
    Strata knows: anything else is not called old."""
    try:
        size = path.stat().st_size
    except OSError:
        return False
    sha = _marked_sha256(path)
    if sha is not None:
        return sha != pins[0][1] and any(sha == p[1] for p in pins[1:])
    return size != pins[0][0] and any(size == p[0] for p in pins[1:])


def set_aside(path: Path) -> None:
    """Give a model file another name in its folder, so Strata's setup downloads the newer file of the same name."""
    aside = path.with_name(path.name + ASIDE_SUFFIX)
    os.replace(path, aside)
    if _mark_of(path).exists():
        os.replace(_mark_of(path), _mark_of(aside))


def settle_aside(path: Path) -> str | None:
    """End an update begun with set_aside(): "updated" when the new file is there and Strata has checked it (its mark
    has the SHA-256), then the old one is deleted; else "restored", the old one is back under its name. None when there
    was nothing to settle. May be called again after a stop at any point."""
    aside = path.with_name(path.name + ASIDE_SUFFIX)
    if not aside.exists():                                 # at most its mark is left, from a stop between two steps
        if _mark_of(aside).exists():
            if path.exists() and not _mark_of(path).exists():
                os.replace(_mark_of(aside), _mark_of(path))
            else:
                _mark_of(aside).unlink()
        return None
    if path.exists() and _marked_sha256(path) is not None:
        aside.unlink()
        _mark_of(aside).unlink(missing_ok=True)
        return "updated"
    os.replace(aside, path)
    if _mark_of(aside).exists():
        os.replace(_mark_of(aside), _mark_of(path))
    elif not _mark_of(path).exists():
        # Strata takes a file without a mark for unfinished while a .part lies beside it (setup.py qwen4_gguf_have)
        for suffix in (".part", ".part.chunks", ".part.src"):
            path.with_name(path.name + suffix).unlink(missing_ok=True)
    return "restored"


def settle_all(models_dir: Path) -> list[tuple[Path, str]]:
    """At the start: settle the updates a stop of the container cut off. Returns the files and what became of them."""
    out = []
    for folder in (p for p in _children(models_dir) if p.is_dir() and not p.is_symlink()):
        names = {p.name.removesuffix(".done").removesuffix(ASIDE_SUFFIX) for p in _children(folder)
                 if p.name.removesuffix(".done").endswith(ASIDE_SUFFIX)}
        for name in sorted(names):
            result = settle_aside(folder / name)
            if result:
                out.append((folder / name, result))
    return out


def _holds_strata_files(path: Path) -> bool:
    """A folder of a family with an engine program of its own: listed file by file. Found by its name (models/<family>)
    or by a .strata file in it; Inkling-2-Mini's GGUF builds with pictures off leave only .gguf files there."""
    if not path.is_dir() or path.is_symlink():
        return False
    return path.name.lower() in NATIVE_FAMILIES or any(p.suffix == ".strata" for p in _children(path))


def _entry(path: Path, kind: str) -> dict:
    size, shared = _size(path)
    out = {"name": path.name, "path": str(path), "kind": kind, "size_bytes": size, "hard_linked": shared,
           "link_target": None}
    if path.is_symlink():
        out["kind"] = "link"
        out["link_target"] = os.readlink(path)
    return out


def _children(folder: Path) -> list[Path]:
    try:
        return sorted((p for p in folder.iterdir() if not p.name.startswith(".")), key=lambda p: p.name.lower())
    except OSError:
        return []


# Files Strata writes beside a model file while and after it downloads it (Strata 0.2.24, its chunked download):
# "<file>.done" when it is complete, "<file>.part" for the unfinished file, "<file>.part.chunks" (the finished pieces)
# and "<file>.part.src" (URL and etag). Since Strata 0.2.29 setup also stamps a file it made itself with
# "<file>.prepared.json" (strata_control/prepared_files.py; a folder keeps its stamp inside), e.g. Qwen4's
# trunk40-<build>.gguf. Longest first, so ".part.chunks" is not read as ".chunks" after ".part".
HELPER_SUFFIXES = (".prepared.json", ".part.chunks", ".part.src", ".done", ".part")
# Marks of a finished file: they go with it, and alone (the file deleted by hand) they are listed as they are.
MARK_SUFFIXES = (".done", ".prepared.json")
# A file Strata fetches in parts (Ling-3.2-Air, Strata 0.2.25; see files_bytes): "<file>.part-01", "<file>.part-02.part"
# with its own .chunks/.src while it downloads, and "<file>.joining" while the parts are joined. All belong to <file>.
_PIECE = re.compile(r"^(.+)\.part-\d+$")
_JOINING = ".joining"


def _base_name(name: str) -> str:
    """The model file a name belongs to: the name without a helper suffix and without a part number."""
    for suffix in HELPER_SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            name = name[: -len(suffix)]
            break
    if name.endswith(ASIDE_SUFFIX):       # the old file while its update runs, also with its own .done mark
        return name[: -len(ASIDE_SUFFIX)]
    piece = _PIECE.match(name)
    if piece:
        return piece.group(1)
    if name.endswith(_JOINING) and len(name) > len(_JOINING):
        return name[: -len(_JOINING)]
    return name


def _grouped(folder: Path) -> list[tuple[str, Path | None, list[Path]]]:
    """The items of a folder by model file: (name, the file or folder itself or None, its helper files)."""
    groups: dict[str, list[Path]] = {}
    for child in _children(folder):
        groups.setdefault(_base_name(child.name), []).append(child)
    out = []
    for name, paths in groups.items():
        main = next((p for p in paths if p.name == name), None)
        out.append((name, main, [p for p in paths if p is not main]))
    return out


def _disk_bytes(path: Path, size: int) -> int:
    """Bytes the disk really holds of a file; its size where that cannot be read."""
    try:
        return path.lstat().st_blocks * 512
    except (OSError, AttributeError):
        return size


def _partial_entry(folder: Path, name: str, helpers: list[Path]) -> dict:
    """A download that has not finished: one entry for the .part file and its .chunks and .src (for a file fetched in
    parts: every part and the .joining file), deleted together. Its size is what the files take on the disk: a .part file
    is written in pieces at their own offsets, so its length soon is nearly the whole file's, with holes. Its path is the file it becomes, which
    is not there yet: the part being fetched changes while it runs, and delete() finds the entry by its path."""
    helpers = [p for p in helpers if ASIDE_SUFFIX not in p.name]   # the old file of a running update is not the download
    sizes = [_size(p) for p in helpers]
    return {"name": name, "path": str(folder / name), "kind": "partial",
            "size_bytes": sum(min(s, _disk_bytes(p, s)) for (s, _), p in zip(sizes, helpers)),
            "hard_linked": any(h for _, h in sizes), "link_target": None, "parts": [str(p) for p in helpers]}


def _file_entries(folder: Path, prefix: str = "") -> list[dict]:
    """Entries for the items of a folder: a complete file (its .done mark goes with it), an unfinished download
    (kind "partial"), or a folder."""
    out = []
    for name, main, helpers in _grouped(folder):
        if main is None and all(h.name.endswith(MARK_SUFFIXES) for h in helpers):
            out.extend({**_entry(h, "file"), "name": prefix + h.name} for h in helpers)  # a mark without its file
            continue
        if main is None:
            entry = _partial_entry(folder, name, helpers)
        else:
            entry = _entry(main, "folder" if main.is_dir() and not main.is_symlink() else "file")
        out.append({**entry, "name": prefix + name})
    return out


# Qwen4-35B-A3B's .strata builds on Strata's main engine (Strata 0.2.32 on NVIDIA and Intel, 0.2.33 also on AMD):
# setup converts each build once into models/qwen4-35b-a3b/main/<build in lowercase>/ (qwen4_family.MAIN_SUBDIR,
# main_paths: dense GGUF, engine pack, expert profile, draft layer, picture reader). One entry per build folder, so
# the page can give each to its build (probe field main_made).
MAIN_SUBDIR = "main"


# Hy4.1-Flash: a build's own file, shard 1 (Strata 0.2.43) or the whole model without its Engram table (GSQ-RCO, 0.2.45);
# setup prepares packs/hy4-flash-<build> from it (hy4_gguf.model_key).
HY41_OWN_FILE = re.compile(r"^Hy4\.1-flash-(?:(?P<shard>.+)-00001-of-00002|(?P<whole>GSQ-RCO-[A-Z0-9_]+))\.gguf$", re.IGNORECASE)


def _keep_linked_builds(path: Path) -> bool:
    """Hy4.1-Flash's builds share shard 2 (63 GB; Xylolabs' builds one of 36 GB). Strata gives it a second name with a hard link, and where the disk has
    none with a symlink to the first name (hy4_gguf.deduplicate_shard2). Before that first name is deleted the file moves
    to the link's name, so the other build keeps it. True when it moved."""
    if path.is_symlink():
        return False
    links = [p for p in _children(path.parent) if p.is_symlink() and os.readlink(p) in (path.name, str(path))]
    if not links:
        return False
    keep = links[0]
    os.replace(path, keep)            # over the link itself
    for other in links[1:]:
        other.unlink()
        other.symlink_to(keep.name)
    return True


def _family_entries(folder: Path) -> list[dict]:
    """The items of a family folder, with a main/ folder listed by its build folders ("<family>/main/compact")."""
    out = []
    for entry in _file_entries(folder, f"{folder.name}/"):
        path = Path(entry["path"])
        if entry["kind"] == "folder" and path.name == MAIN_SUBDIR and any(p.is_dir() for p in _children(path)):
            out.extend(_file_entries(path, f"{folder.name}/{MAIN_SUBDIR}/"))
            continue
        own = HY41_OWN_FILE.match(path.name)
        if own and entry["kind"] == "file":
            pack = folder.parent.parent / "packs" / f"{folder.name.lower()}-{(own['shard'] or own['whole']).lower()}"
            if pack.is_dir():
                entry["pack"], entry["pack_bytes"] = str(pack), _size(pack)[0]
        out.append(entry)
    return out


# Hy4.1-Flash (Strata 0.2.45, hy4_flash.session_cache_dir()): the engine parks earlier conversations here, up to 32 GiB, to go
# on with them faster. Not a model, but it takes space on the same disk; the engine starts without it (session_disk.hpp).
# Qwen4-35B-A3B (serve/qwen4_kind.py conversation_spill_args(), engine conversation_spill.hpp): with Strata 0.2.47 its engine kept them
# across restarts; since 0.2.48 only when asked to (--conversation-spill-persist). What 0.2.47 left lies in fp-<model> folders of a folder it shares with Flash-Next's engine; that one's are named
# <pid>-<nonce> and go at its next start, so only fp-* counts here.
PARKED_DIRS = {"hy4-flash": "sessions/hy4-flash", "qwen4-35b-a3b": "conversation-spill"}


def parked(strata_data: Path) -> list[dict]:
    """The parked conversations of each family that has some, as entries the pages can delete."""
    out = []
    for family, name in PARKED_DIRS.items():
        folder = strata_data / name
        if not folder.is_dir() or folder.is_symlink():
            continue
        found = _children(folder)
        if family == "qwen4-35b-a3b":
            found = [f for p in found if p.is_dir() and p.name.startswith("fp-") for f in _children(p) if not f.name.startswith(".")]
        files = [p for p in found if p.is_file()]
        if files:
            out.append({**_entry(folder, "parked"), "name": name, "family": family, "files": len(files)})
    return out


def listing(strata_data: Path, own_root: Path) -> dict:
    """Both lists. `strata_data` is /data/Strata-data, `own_root` is /models."""
    models, packs = strata_data / "models", strata_data / "packs"
    strata = []
    for entry in _file_entries(models):
        path = Path(entry["path"])
        if entry["kind"] == "folder" and _holds_strata_files(path):
            strata.extend(_family_entries(path))
            continue
        pack = packs / path.name.lower()
        if path.is_dir() and pack.is_dir():
            entry["pack"] = str(pack)
            entry["pack_bytes"] = _size(pack)[0]
        strata.append(entry)
    own = [_entry(p, "folder" if p.is_dir() else "file") for p in _children(own_root)]
    return {"strata_dir": str(models), "own_dir": str(own_root), "own_exists": own_root.is_dir(),
            "own_writable": own_root.is_dir() and os.access(own_root, os.W_OK), "strata": strata, "own": own,
            "parked": parked(strata_data)}


def delete(path_text: str, strata_data: Path, own_root: Path) -> dict:
    """Delete one listed entry. A Strata model takes its pack and its .done mark with it. Returns the bytes removed."""
    current = listing(strata_data, own_root)
    entry = next((e for e in current["strata"] + current["own"] + current["parked"] if e["path"] == path_text), None)
    if entry is None:
        raise FileError("This entry is not in the lists (any more). Reload the page.")
    path, moved = Path(entry["path"]), False           # moved: another build keeps the file, so nothing is freed
    if entry in current["own"] and not current["own_writable"]:
        raise FileError(f"{own_root} is mounted read-only, so the web UI cannot delete there. Mount it without :ro, or delete on the host.")
    if entry["kind"] == "partial":
        for part in entry["parts"]:                    # an unfinished download: the .part file and its helpers
            Path(part).unlink(missing_ok=True)
    elif entry["kind"] in ("link", "file"):
        moved = entry in current["strata"] and _keep_linked_builds(path)
        if not moved:
            path.unlink()                              # a link: only the link, never what it points to
        for suffix in MARK_SUFFIXES:                   # its .done and .prepared.json marks
            mark = path.with_name(path.name + suffix)
            if entry in current["strata"] and mark.is_file():
                mark.unlink()
    else:
        shutil.rmtree(path)
    # Space comes back only for files with no other name: a link frees nothing, hard-linked files neither.
    freed = 0 if entry["kind"] == "link" or entry["hard_linked"] or moved else entry["size_bytes"]
    if entry.get("pack"):
        shutil.rmtree(entry["pack"], ignore_errors=True)
        freed += entry.get("pack_bytes", 0)
    return {"deleted": entry["path"], "pack": entry.get("pack"), "freed_bytes": freed}
