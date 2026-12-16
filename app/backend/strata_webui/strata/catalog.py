"""Strata's model lists: the installed models and the catalog of prepared models the desktop app offers."""

from __future__ import annotations

from pathlib import Path

from ..core.commands import Runner, first_json, last_json_line

CATALOG_TIMEOUT_S = 60
MODELS_TIMEOUT_S = 60


def installed_models(strata_bin: Path, runner: Runner) -> dict:
    """`strata models list --output json`: {"models": [...], "error": str | None}."""
    code, stdout = runner([str(strata_bin), "models", "list", "--output", "json"], MODELS_TIMEOUT_S)
    data = first_json(stdout)
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return {"models": [], "error": f"`strata models list` gave no readable answer (exit code {code})."}
    return {"models": data["models"], "error": None}


# Runs inside the image's Python with Strata's own modules. This is an internal interface
# (IMPLEMENTATION.md, section 6), so every field is optional and a failure only hides the catalog.
CATALOG_PROBE = r"""
import json, os, sys
terminal = os.path.dirname(os.path.dirname(os.path.realpath(sys.argv[1])))
for extra in (terminal, os.path.join(terminal, "lib")):
    if os.path.isdir(extra) and extra not in sys.path:
        sys.path.insert(0, extra)
from strata_cli.launch.catalog import Catalog
cat = Catalog()
hw = cat.hardware()
rows = []
try:
    families = cat.tables()[1]  # family -> {"tag": folder prefix, ...}: Strata's model folder is tag + model (Catalog.model_folder)
except Exception:
    families = {}
def context_list(family, model):
    try:
        return sorted({int(c) for c in cat.contexts_for(family, model)})
    except Exception:
        return []
try:
    own = cat.strata.own_families()  # families with an engine path of their own (Qwen3.6-35B-A3B): one card, no RAM modes
except Exception:
    own = {}
# Families with an engine program and .strata files of their own (Strata 0.2.18 and later): Tencent Hy4-Flash
# ("hy4"), Inkling-2-Mini ("inkling"), inclusionAI Ling-3.2-Air ("ling32", 0.2.25) and Qwen4-35B-A3B ("qwen4",
# 0.2.26). own_families() marks them with that key. Every build of such a family lives in one folder,
# models/<family> (Catalog.model_folder, strata_mcp.expected_files).
NATIVE_KINDS = ("hy4", "inkling", "ling32", "qwen4")
def loadable(size, fam):
    if size.get("offered", True) is not False:
        return True
    try:
        cat.resolve(str(size.get("model")), fam.get("family"))
        return True
    except ValueError:
        return False
    except Exception:
        return None
def native_kind(family):
    entry = own.get(family) or {}
    return next((k for k in NATIVE_KINDS if entry.get(k)), None)
def family_module(kind):
    try:
        import importlib
        return importlib.import_module("strata_control." + kind + "_family")
    except Exception:
        return None
def hy4_gguf_build(kind, model):
    # AngelSlim's Hy4-Flash GGUF builds (Strata 0.2.25, NVIDIA only): `strata launch` does not download them
    # (strata_cli/launch/cmd.py refuses with its own message), only setup.py or the desktop app does.
    if kind != "hy4":
        return False
    try:
        from strata_control import hy4_gguf
        return bool(hy4_gguf.is_build(model))
    except Exception:
        return False
def planned_files(kind, model, nfit):
    # Qwen4-35B-A3B: Strata's plan for this computer names the files it fetches (strata_mcp.py qwen4_fit_row "files"):
    # the PLE table is Q8_0 when the RAM holds it, else Q4. Sizes from the family's pins.
    if kind != "qwen4" or not isinstance(nfit, dict) or not isinstance(nfit.get("files"), list):
        return None
    # A build whose engine reads no pictures (Strata's own builds on NVIDIA/AMD with an engine older than 0.1.75,
    # qwen4_family.vision_ready) gets no picture reader: setup leaves it out although the fit row names it (seen with
    # Compact, Strata 0.2.27).
    mod = family_module(kind)
    try:
        pins = {v[0]: v[1] for v in mod.gguf_files(model).values()} if mod.is_gguf_build(model) else {}
        names = list(nfit["files"])
        try:
            if not mod.vision_ready(model, nfit.get("backend")):
                names = [n for n in names if "vision" not in n.lower()]
        except Exception:
            pass
        return [{"name": n, "bytes": pins.get(n) or mod.size_of(n)} for n in names]
    except Exception:
        return None
def option_files(kind, model):
    # Qwen4-35B-A3B's .strata builds: the files that follow the form's options (--ple q4|q8, --loop on), so the download
    # progress can count the right ones (qwen4_family.PLE_FILES, LOOP_FILE).
    if kind != "qwen4":
        return None
    mod = family_module(kind)
    try:
        if mod.is_gguf_build(model):
            return gguf_ple_files(mod, model)
        out = {k.lower(): {"name": n, "bytes": mod.size_of(n)} for k, n in mod.PLE_FILES.items()}
        out["loop"] = {"name": mod.LOOP_FILE, "bytes": mod.size_of(mod.LOOP_FILE)}
        return out
    except Exception:
        return None
def gguf_ple_files(mod, model):
    # Strata 0.2.32: ISTA-DASLab's K-quant builds and GSQ-RCO-IQ3_S may run with a full-precision PLE table (--ple bf16)
    # instead of their own (--ple default); setup then fetches the chosen table in place of shard 2
    # (qwen4_family.ple_choice_words, gguf_ple_role, gguf_files). None for a build without the choice.
    if not hasattr(mod, "ple_choice_words"):
        return None
    words = mod.ple_choice_words(model)
    if not words:
        return None
    files = mod.gguf_files(model)
    own = files["shard2"][0]
    out = {}
    for w in words:
        name, size = files[mod.gguf_ple_role(model, w["id"])][:2]
        out[w["id"]] = {"name": name, "bytes": int(size), "replaces": own}
    return out
def ple_choices(kind, model):
    # The values `strata launch --ple` takes for this build (Strata 0.2.32): q4/q8 for the .strata builds
    # (qwen4_family.PLE_FILES), default/bf16 for the GGUF builds that offer the choice, none for the other GGUF builds.
    if kind != "qwen4":
        return []
    mod = family_module(kind)
    try:
        if mod.is_gguf_build(model):
            return [w["id"] for w in mod.ple_choice_words(model)] if hasattr(mod, "ple_choice_words") else []
        return [k.lower() for k in mod.PLE_FILES]
    except Exception:
        return []
def native_files(kind, model):
    # The files Strata downloads for one build. Inkling-2-Mini (Strata 0.2.23): the DFlash 2 drafter
    # dflash2.safetensors sits beside every build and is named only with drafter=True (setup.py inkling_fetch_dflash2).
    # Ling-3.2-Air and Qwen4-35B-A3B: the MTP sidecar is part of the download set (mtp auto is the default).
    # Qwen4's Unsloth GGUF builds: shard 1, shard 2 (the PLE table) and the picture reader; their drafter is built at
    # install, not downloaded (qwen4_family.gguf_files_of).
    mod = family_module(kind)
    try:
        if hy4_gguf_build(kind, model):
            from strata_control import hy4_gguf
            return [{"name": n, "bytes": hy4_gguf.size_of(n)} for n in hy4_gguf.files_of(model, True)]
        if kind == "qwen4" and mod.is_gguf_build(model):
            pins = mod.gguf_files(model)
            return [{"name": n, "bytes": next((v[1] for v in pins.values() if v[0] == n), None)}
                    for n in mod.gguf_files_of(True, False, model)]
        if kind == "inkling":
            names = mod.files_of(model, True, drafter=True)
        elif kind in ("ling32", "qwen4"):
            names = mod.files_of(model, True, True)
        else:
            names = mod.files_of(model, True)
        return [{"name": n, "bytes": mod.size_of(n)} for n in names]
    except Exception:
        return None
def gguf_made(kind, model):
    # Qwen4-35B-A3B's GGUF builds (Unsloth's UD-* since 0.2.26, ISTA-DASLab's GSQ-RCO-* since 0.2.29): setup makes
    # files beside the download. The trunk view is the build's own (trunk40.gguf for the default build UD-Q4_K_XL,
    # trunk40-<build>.gguf for the others: qwen4_family.gguf_trunk_view); the draft layer folder (mtp-rt for the
    # Unsloth builds, mtp-rt-blk40 for the builds with the draft layer in their own file: gguf_mtp_rt_name) and the
    # expert profile are shared. None for every other build.
    if kind != "qwen4":
        return None
    mod = family_module(kind)
    try:
        if not mod.is_gguf_build(model):
            return None
        rt = mod.gguf_mtp_rt_name(model) if hasattr(mod, "gguf_mtp_rt_name") else mod.GGUF_MTP_RT
        return {"trunk": mod.gguf_trunk_view(model), "mtp_rt": rt, "profile": mod.GGUF_PROFILE_FILE}
    except Exception:
        return None
def main_made(kind, model):
    # Qwen4-35B-A3B's .strata builds (Strata 0.2.32/0.2.33): the folder setup converts the build into for Strata's
    # main engine, relative to the family folder (qwen4_family.main_paths: "main/compact"). None for the GGUF builds
    # and every other family.
    if kind != "qwen4":
        return None
    mod = family_module(kind)
    try:
        if model not in getattr(mod, "BUILDS", ()) or not hasattr(mod, "main_paths"):
            return None
        d = mod.main_paths("m", model)["dir"]
        return os.path.relpath(str(d), "m").replace(os.sep, "/")
    except Exception:
        return None
def build_files(kind, model):
    # Files of one build whose names do not carry the build id: UkisAI's Swift GGUFs (Strata 0.2.31) are downloaded
    # as "Swift-Qwen4-35B-A3B-GSQ-RCO-<quant>-00001-of-00002.gguf" for the build "UkisAI-GSQ-RCO-<quant>"
    # (qwen4_family.gguf_files, shard 1). Shard 2 and the picture reader are shared by several builds.
    if kind != "qwen4":
        return []
    mod = family_module(kind)
    try:
        if not mod.is_gguf_build(model):
            return []
        return [mod.gguf_files(model)["shard1"][0]]
    except Exception:
        return []
def tier_update(kind, model, size, nfit):
    # Qwen4-35B-A3B Compact and Balanced (Strata 0.2.30): an installed .strata v2 file has update_available when the
    # v3 file is out. v3 has the same local name (qwen4_family.MODEL_FILES, told apart by size), so it is not an old
    # name like Inkling's; Strata updates it with `strata models update`, not by running setup again. The hint is
    # Strata's plain line for AMD and Intel ("v3 may run slower on this PC.", qwen4_family.tier_update_hint).
    if kind != "qwen4" or not size.get("update_available"):
        return None
    mod = family_module(kind)
    try:
        name = mod.MODEL_FILES[model]
        new_bytes = int(mod.FILES[name][0])
    except Exception:
        return None
    hint = nfit.get("update_hint") if isinstance(nfit, dict) else None
    return {"file": name, "new_bytes": new_bytes, "hint": hint if isinstance(hint, str) and hint else None}
def route_move(kind, model, size):
    # Qwen4-35B-A3B Compact, Balanced, Ultra (Strata 0.2.33): an installed run config still on strata-q4-lite that
    # Strata's route rule now sends to its main engine (AMD: RX 6000, 7000, 9000, Strix Halo). Only the desktop app's
    # Load, `strata update` and `strata models move-to-main` move it; `strata launch` keeps it where it is. Strata's own
    # check (route_move_cmd.check, qwen4_move.of_config): minutes, free disk, whether it can start now, its note when not.
    if kind != "qwen4" or not size.get("installed"):
        return None
    mod = family_module(kind)
    try:
        from strata_cli import route_move_cmd
        path = cat.installed_config(mod.TAG + str(model).lower())
        info = route_move_cmd.check(path) if path else None
        if not isinstance(info, dict) or not info.get("needed"):
            return None
        note = info.get("note")
        return {"file": mod.MODEL_FILES[model], "minutes": info.get("minutes"), "need_gb": info.get("need_gb"),
                "free_gb": info.get("free_gb"), "ok": bool(info.get("ok")), "note": note if isinstance(note, str) and note else None,
                "pictures_dropped": bool(info.get("pictures_dropped"))}
    except Exception:
        return None  # an older Strata without the move
def qwen4_dflash2(kind, model, nfit):
    # Qwen4-35B-A3B (Strata 0.2.29): whether DFlash2 drafting can be chosen, judged by Strata with the card and the
    # installed engine (qwen4_family.dflash2_ready; 0.2.33: also AMD by card class, Pascal/Volta, Intel, the Mac).
    # None where Strata cannot say (older Strata, other families).
    if kind != "qwen4":
        return None
    if isinstance(nfit, dict) and isinstance(nfit.get("dflash2_ready"), bool):
        return nfit["dflash2_ready"]  # Strata's fit row, judged with the card's architecture (strata_mcp.py)
    mod = family_module(kind)
    if not hasattr(mod, "dflash2_ready"):
        return None
    try:
        return bool(mod.dflash2_ready(model, nfit.get("backend") if isinstance(nfit, dict) else None))
    except Exception:
        return None
def qwen4_dflash2_lines(kind, nfit):
    # Strata 0.2.33: the one line its Drafting menu shows beside DFlash2 (strata_mcp.py fit row): dflash2_note why it
    # cannot be chosen here, dflash2_hint where it can but was measured slower. Passed on unchanged; None when absent.
    if kind != "qwen4" or not isinstance(nfit, dict):
        return None, None
    note, hint = nfit.get("dflash2_note"), nfit.get("dflash2_hint")
    return (note if isinstance(note, str) and note else None), (hint if isinstance(hint, str) and hint else None)
def qwen4_engine(kind, model, nfit):
    # Qwen4-35B-A3B (Strata 0.2.28): whether a build reads pictures and how many requests it serves at once depend on
    # the installed engine (qwen4_family.ENGINE_FEATURE_MIN, 0.1.75 and newer): vision_ready and parallel_offered.
    # The .strata builds take up to PARALLEL_MAX on strata-q4-lite (AMD) and MAIN_PARALLEL_MAX on the main engine (NVIDIA,
    # 0.2.32); the GGUF builds and older engines one at a time. On AMD 0.2.33 runs one request on the main engine and
    # several still on strata-q4-lite (qwen4_family.parallel_offered), so the limit there stays PARALLEL_MAX.
    if kind != "qwen4":
        return None, None
    mod = family_module(kind)
    backend = nfit.get("backend") if isinstance(nfit, dict) else None
    try:
        pictures = bool(mod.vision_ready(model, backend))
    except Exception:
        pictures = None
    try:
        # Strata 0.2.32: on NVIDIA the .strata builds run on the main strata engine, which takes at most
        # MAIN_PARALLEL_MAX (8); on AMD several requests run on strata-q4-lite, which keeps PARALLEL_MAX
        if hasattr(mod, "main_parallel_offered") and mod.main_parallel_offered(model, backend):
            parallel = int(mod.MAIN_PARALLEL_MAX)
        else:
            parallel = int(mod.PARALLEL_MAX) if mod.parallel_offered(model, backend) else 1
    except Exception:
        parallel = None
    return pictures, parallel
def native_old_files(kind, model):
    # Names an older Strata wrote that this one still uses when they are on disk (Inkling-2-Mini 0.2.23: the
    # 0.2.22 picture reader, the 0.2.22 SQ-20 file), and drafter files it no longer uses (DSpark, mtp.safetensors).
    mod = family_module(kind)
    if kind != "inkling" or mod is None:
        return [], []
    used = [getattr(mod, "VISION_FILE_V1", None), *(getattr(mod, "LEGACY_BUILD_FILES", {}) or {}).get(model, ())]
    unused = [getattr(mod, "MTP_FILE", None), getattr(mod, "DSPARK_GGUF_FILE", None)]
    return [n for n in used if n], [n for n in unused if n]
# Every family of the table, as Catalog.rows() lists them since Strata 0.2.16 (#5869).
for fam in cat.strata.model_table(hw):
    kind = native_kind(fam.get("family"))
    for size in fam.get("sizes") or []:
        fit = size.get("context_fit")  # own-path families: the card's need before the context, and bytes per context token
        nfit = size.get(kind) if kind else None  # native families: Strata's placement for this computer (hy4_fit / inkling_fit)
        contexts = context_list(fam.get("family"), size.get("model"))
        old_used, old_unused = native_old_files(kind, size.get("model"))
        planned = planned_files(kind, size.get("model"), nfit)
        reads_pictures, parallel_max = qwen4_engine(kind, size.get("model"), nfit)
        rows.append({
            "family": fam.get("family"), "family_title": fam.get("title"), "model": size.get("model"),
            "about": size.get("about"), "experts_gb": size.get("experts_gb"),
            "download_gb": (round(sum(f["bytes"] for f in planned) / 1e9, 2) if planned and all(isinstance(f["bytes"], int) for f in planned)
                            else size.get("download_gb")),
            "memory_gb": size.get("memory_gb"), "installed": bool(size.get("installed")),
            "experimental": bool(size.get("experimental") or fam.get("experimental")), "images": bool(size.get("images")),
            "own_path": bool((own.get(fam.get("family")) or {}).get("own_path")) and not kind,
            "context_fit": fit if isinstance(fit, dict) else None,
            "native": kind, "native_fit": nfit if isinstance(nfit, dict) else None,
            "files": planned or (native_files(kind, size.get("model")) if kind else None),
            "option_files": option_files(kind, size.get("model")),
            "ple_choices": ple_choices(kind, size.get("model")),
            "old_files": old_used, "retired_files": old_unused,
            # Strata 0.2.23: a build it no longer offers is listed only while installed (offered False); an installed
            # file older than the one offered now has update_available (Inkling-2-Mini SQ-20 of 0.2.22)
            "offered": size.get("offered", True) is not False, "update": bool(size.get("update_available")),
            "tier_update": tier_update(kind, size.get("model"), size, nfit),
            "route_move": route_move(kind, size.get("model"), size),
            "build_files": build_files(kind, size.get("model")),
            # whether `strata launch` takes this build: Strata's own name lookup (Catalog.resolve), asked only for a
            # build it no longer offers. Strata 0.2.29 lists old Inkling builds while installed but refuses to load
            # them ("There is no model called ..."); the page marks those red (user, 2026-12-13)
            "loadable": loadable(size, fam),
            "manual_download": hy4_gguf_build(kind, size.get("model")),
            "reads_pictures": reads_pictures, "parallel_max": parallel_max,
            "gguf_made": gguf_made(kind, size.get("model")),
            "main_made": main_made(kind, size.get("model")),
            "dflash2": qwen4_dflash2(kind, size.get("model"), nfit),
            "dflash2_note": qwen4_dflash2_lines(kind, nfit)[0], "dflash2_hint": qwen4_dflash2_lines(kind, nfit)[1],
            "folder": str(fam.get("family") or "") if kind
                else (families.get(fam.get("family")) or {}).get("tag", "") + str(size.get("model") or ""),
            "contexts": contexts,
            "max_context": max(contexts) if contexts else None,
        })
print(json.dumps({"rows": rows, "contexts": [int(c) for c in cat.contexts()]}))
"""


def model_catalog(python_bin: Path, strata_bin: Path, runner: Runner) -> dict:
    code, stdout = runner([str(python_bin), "-I", "-c", CATALOG_PROBE, str(strata_bin)], CATALOG_TIMEOUT_S)
    data = last_json_line(stdout)
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        return {"rows": [], "contexts": [], "error": f"Strata's model list could not be read (exit code {code}). Type family and version yourself."}
    return {"rows": data["rows"], "contexts": data.get("contexts") or [], "error": None}
