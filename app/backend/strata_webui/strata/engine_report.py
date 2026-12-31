"""What the engine itself reports about its memory, read from its log (the run that started last).

The engine writes these lines once while it starts (engine 0.1.55, Strata v0.2.9). They are plain text, not an
interface, so every value is optional: a line that is missing or worded differently just leaves its field out.
"""

from __future__ import annotations

import re
from pathlib import Path

RUN_START = re.compile(r"^\[strata\] (\S+ \S+) engine started")
# Since Strata v0.2.22 (#7044) Control passes the conversation cache itself on a PC (or container limit) with a lot of
# RAM: "--conversation-cache-mib N" in the arguments of the "engine started" line, and the engine then writes no
# "sized from the free RAM" line. A value set by hand ends up there too; 0 means the cache is off.
CONVERSATION_FLAG = re.compile(r"\s--conversation-cache-mib (\d+)(?:\s|$)")
# Hy4-Flash and Inkling-2-Mini: the expert limits Strata's setup worked out for this computer, also in the arguments of
# that line (setup.py install_hy4_flash / inkling_expert_flags, Strata 0.2.22). strata-inkling reads both as GiB (#6792);
# --ssd-experts: what fits in neither is read from the SSD. Left out on a layer split or unified memory.
# NemoChonk-Nano-95B-A7B's .strata builds (Strata 0.2.35, serve/nemochonk_kind.py memory_args, taken from its source,
# not from a real log yet): Strata writes "--ram-gib X" (the RAM the experts may pin, worked out at every start) and,
# only with a VRAM reserve, "--vram-gib N" for the first card ("--vram-gib1" for the second, not read here).
# Hy4.1-Flash (Strata 0.2.43, strata_control/hy4_flash.py config(), from its source): strata-hy4, since 0.2.47 strata-hy4-gguf, gets "--expert-vram X".
NATIVE_FLAGS = {
    "native_vram_cap_gib": re.compile(r"(?:\s--(?:vram-experts-gb|vram-gib)|/strata-hy4(?:-gguf)? .*?\s--expert-vram) ([\d.]+)(?:\s|$)"),
    "native_ram_cap_gib": re.compile(r"\s--(?:ram-experts-gb|ram-gib) ([\d.]+)(?:\s|$)"),
}
SSD_FLAG = re.compile(r"\s--ssd-experts(?:\s|$)")
PATTERNS = {
    # "--batch: 3 slot sessions on CUDA0 (0.56 GiB each); 17.97 GiB free"
    "sessions": re.compile(r"--batch: (\d+) slot sessions on \S+ \(([\d.]+) GiB each\)"),
    # "expert cache 8114 slots, 15.44 GiB of VRAM" (one line per card on a split)
    "vram_experts": re.compile(r"expert cache (\d+) slots, ([\d.]+) GiB of VRAM"),
    # "resident RAM mode: 11.37 GiB of experts in RAM (page-locked)"
    "resident": re.compile(r"resident RAM mode: ([\d.]+) GiB of experts in RAM"),
    # "loaded 24.02 GiB at 3.02 GiB/s": the expert arena, all experts in RAM (normal mode)
    "arena": re.compile(r"strata generate: loaded ([\d.]+) GiB at"),
    # "conversation cache sized from the free RAM: 8192 MiB for up to 4 parked conversations"
    "conversation": re.compile(r"conversation cache sized from the free RAM: (\d+) MiB"),
    # "strata mtp: draft layer loaded, 839 MiB of VRAM"
    "mtp": re.compile(r"draft layer loaded, (\d+) MiB of VRAM"),
    # "900 MiB of VRAM free with everything loaded"
    "vram_free": re.compile(r"(\d+) MiB of VRAM free with everything loaded"),
    # Qwen3.6-35B-A3B runs on its own engine (strata-q36) with its own lines. Taken from the engine's source
    # (engine/src/qwen35/q36_engine.cu, Strata v0.2.17), not from a real log yet.
    # "strata-q36: 2 sessions (--batch): 1.51 GiB of VRAM each at a context of 32768 (3.02 GiB in all), ..."
    "q36_sessions": re.compile(r"strata-q36: (\d+) sessions \(--batch\): ([\d.]+) GiB of VRAM each"),
    # "strata-q36: every routed expert in VRAM (19.80 GiB) in 4.1 s": nothing of the experts in RAM
    "q36_all_vram": re.compile(r"strata-q36: every routed expert in VRAM \(([\d.]+) GiB\)"),
    # "strata-q36: hybrid experts: 120 of 256 per layer in VRAM (9.30 GiB), all 19.80 GiB in pinned host memory, ..."
    "q36_hybrid": re.compile(r"strata-q36: hybrid experts: \d+ of \d+ per layer in VRAM \(([\d.]+) GiB\), all ([\d.]+) GiB in \S+ host memory"),
    # Qwen4-35B-A3B's .strata builds on the main strata engine (every card since Strata 0.2.34, which dropped
    # strata-q4-lite; taken from its source, engine/src/program/generate.cpp): the card's share is the usual
    # "expert cache N slots" line, the RAM's share this one:
    # "strata generate: Q4S page-locked tier: 4096 experts (1024 without a slot, then the coldest the prompt path borrows;
    #  4096 asked), 6.50 GiB of RAM, 3.1 s; ..."
    "q4s_tier": re.compile(r"Q4S page-locked tier: \d+ experts \(.*?\), ([\d.]+) GiB of RAM"),
    # NemoChonk-Nano-95B-A7B's .strata builds on strata-nemochonk (its ncx engine, seen in a local run with Strata 0.2.35):
    # "[ncx] experts: POOL 6974 exact-size hot slots + 128 scratch x 3.19 MiB (16.73 GiB VRAM), pinned RAM 30.48 GiB, ..."
    # "elastic VMM": with a growing context cache or, since 0.2.47, with the picture reader on the card
    "ncx_pool": re.compile(r"\[ncx\] experts: POOL \d+ .*?\(([\d.]+) GiB VRAM(?:, elastic VMM)?\)(?:, pinned RAM ([\d.]+) GiB)?"),
    # The same on two cards (0.2.47, seen): "[ncx] experts: PEER EP-2 (host-staged), GPU0 8.49 GiB (37.7% of bytes, ...) + GPU1 14.04 GiB; ...";
    # not all in VRAM (seen with 0.2.48): "... PEER-POOL (host-staged), GPU1 12.03 GiB (4936 experts) + GPU0 POOL 15.79 GiB (7580 hot + 128 scratch, ...) + pinned RAM 18.69 GiB + ..."
    "ncx_peer": re.compile(r"\[ncx\] experts: PEER EP-2 .*?GPU0 ([\d.]+) GiB .*?\+ GPU\d+ ([\d.]+) GiB"),
    "ncx_peer_pool": re.compile(r"\[ncx\] experts: PEER-POOL .*?GPU\d+ ([\d.]+) GiB \((\d+) experts\) \+ GPU0 POOL ([\d.]+) GiB .*?\+ pinned RAM ([\d.]+) GiB"),
    # Ling-3.2-Air on strata-ling32 (engine/src/ling32/ling32_main.cpp, seen in a local run with Strata 0.2.27):
    # "tier store ready: 18.01 GiB on the card, 36.93 GiB pinned, start-up fill 347.5 s"
    "ling_tiers": re.compile(r"tier store ready: ([\d.]+) GiB on the card, ([\d.]+) GiB pinned"),
    # A second card as helper holds experts of its own (seen on 2026-12-29 with Strata 0.2.45); Strata's /metrics counts the main
    # card only. Hy4.1-Flash: "HY4_FLASH_PEER_TIER dev=1 layers=11/41 moe=11.12GiB dense_tp=(...) ..."; Qwen3.6:
    # "strata-q36: CUDA1: 5240 experts, 9.36 GiB on the second card (131 of 256 per layer, ...)"
    "hy4_helper": re.compile(r"HY4_FLASH_PEER_TIER .*?\blayers=(\d+)/(\d+) moe=([\d.]+)GiB"),
    "q36_helper": re.compile(r"strata-q36: CUDA\d+: (\d+) experts, ([\d.]+) GiB on the second card"),
}
MAX_LOG_BYTES = 16 * 1024 * 1024
GIB_PER_MIB = 1 / 1024


def memory_report(path: Path) -> dict | None:
    """Memory figures of the last run in this engine log, in GiB. None if the log has no run."""
    try:
        if path.stat().st_size > MAX_LOG_BYTES:
            return None
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    start = None
    for i, line in enumerate(lines):
        if RUN_START.match(line):
            start = i
    if start is None:
        return None
    return parse(lines[start:])


def parse(lines: list[str]) -> dict:
    """The figures found in one run's lines. Missing ones are left out."""
    out: dict = {}
    cache_gib = 0.0
    for line in lines:
        m = RUN_START.match(line)
        if m:
            out["started"] = m.group(1)
            flag = CONVERSATION_FLAG.search(line)
            if flag:
                out["conversation_gib"] = round(int(flag.group(1)) * GIB_PER_MIB, 2)
            for key, pattern in NATIVE_FLAGS.items():
                found = pattern.search(line)
                if found:
                    out[key] = float(found.group(1))
            if SSD_FLAG.search(line):
                out["native_ssd"] = True
            continue
        for key, pattern in PATTERNS.items():
            m = pattern.search(line)
            if not m:
                continue
            if key in ("sessions", "q36_sessions"):
                out["sessions"] = int(m.group(1))
                out["session_gib"] = float(m.group(2))
            elif key == "hy4_helper":    # whole layers, every layer with the same number of experts
                out["helper_experts_share"] = int(m.group(1)) / max(1, int(m.group(2)))
                out["helper_experts_gib"] = float(m.group(3))
            elif key == "q36_helper":
                out["helper_experts"] = int(m.group(1))
                out["helper_experts_gib"] = float(m.group(2))
            elif key == "q36_all_vram":
                out["vram_experts_gib"] = float(m.group(1))
                out["ram_experts_gib"] = 0.0
            elif key == "ncx_pool":
                out["vram_experts_gib"] = float(m.group(1))
                if m.group(2):
                    out["ram_experts_gib"] = float(m.group(2))
            elif key == "ncx_peer":
                out["vram_experts_gib"] = round(float(m.group(1)) + float(m.group(2)), 2)
                out["ram_experts_gib"] = 0.0
            elif key == "ncx_peer_pool":
                out["vram_experts_gib"] = round(float(m.group(1)) + float(m.group(3)), 2)
                out["ram_experts_gib"] = float(m.group(4))
                out["helper_experts"] = int(m.group(2))
                out["helper_experts_gib"] = float(m.group(1))
                out["helper_in_cache_mib"] = True   # /metrics: expert_slots is the main card's, expert_cache_mib both cards' (0.2.48)
            elif key == "ling_tiers":
                out["vram_experts_gib"] = float(m.group(1))
                out["ram_experts_gib"] = float(m.group(2))
            elif key == "q36_hybrid":
                out["vram_experts_gib"] = float(m.group(1))
                out["ram_experts_gib"] = float(m.group(2))
            elif key == "vram_experts":
                cache_gib += float(m.group(2))
                out["vram_experts_gib"] = round(cache_gib, 2)
            elif key == "q4s_tier":
                out["ram_experts_gib"] = float(m.group(1))
            elif key == "resident":
                out["ram_experts_gib"] = float(m.group(1))
            elif key == "arena":
                out.setdefault("arena_gib", float(m.group(1)))
            elif key == "conversation":
                out["conversation_gib"] = round(int(m.group(1)) * GIB_PER_MIB, 2)
            elif key == "mtp":
                out["mtp_gib"] = round(int(m.group(1)) * GIB_PER_MIB, 2)
            elif key == "vram_free":
                out["vram_free_gib"] = round(int(m.group(1)) * GIB_PER_MIB, 2)
    # Without the resident RAM mode the whole expert arena stays in RAM.
    if "ram_experts_gib" not in out and "arena_gib" in out:
        out["ram_experts_gib"] = out["arena_gib"]
    return out
