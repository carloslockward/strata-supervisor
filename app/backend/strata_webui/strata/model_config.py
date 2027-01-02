"""Per-model settings in /config/models/<name>.toml and their `strata launch` flags.

These files are authoritative (IMPLEMENTATION.md, section 5, point 6): the launch always gets
`--save-preset <name>` and never `--preset <name>`, so a setting deleted here does not live on in
Strata's own preset. (preset_extra() goes through a preset file of its own, written new for every launch.) The files are flat, read with tomllib and written by the small writer below,
so they stay easy to edit by hand on the host.
"""

from __future__ import annotations

import os
import re
import tempfile
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .launcher import LaunchError, check_model_name
from .own_models import hy41_first_shard
from ..core.ownership import Owner, set_file_owner

KV_FORMATS = ("int8", "k8v4", "q4_0", "fp16")
# Families with KV formats of their own (Strata 0.2.21 and later). "" in the file means Strata's default (no --kv).
# Inkling-2-Mini: strata_cli/launch/settings.py inkling_kv_modes (fp16 and fp8 everywhere, k8v8 and k8v4 on CUDA; on HIP,
# Metal and SYCL Strata turns those two into fp8 and says so). Qwen3.6-35B-A3B: its engine takes fp32 (the default), fp16,
# fp8 and fp4, but `strata launch --kv` accepts only fp16 and fp8 of them (settings.py KV_MODES; runner.py passes those on
# for arch qwen35moe). Ornith-1.5-35B-A3B (Strata 0.2.23, #7134) is the same architecture on the same engine path,
# so the same two. Inkling-2-Mini's default since Strata 0.2.24 is "auto": fp8 on NVIDIA cards, fp16 elsewhere. Hy4.1-Flash
# (Strata 0.2.43, hy4_gguf.KV_CHOICES): int8, its default, and fp16; the Hy4.0 .strata builds none (own_kv_formats). A Flash-Next value left in such a file (int8, the old default) also means Strata's
# default: it is accepted and not passed on. Qwen4-35B-A3B (Strata 0.2.26): int8 (its default), fp16, k8v4, q4_0, and fp8
# on CUDA only (strata_control/qwen4_family.py KV_CHOICES, KV_BACKENDS; runner.py passes --kv for it). Ling-3.2-Air
# (Strata 0.2.25): none (runner.py passes --kv only to the non-native families and Qwen4). NemoChonk-Nano-95B-A7B
# (Strata 0.2.35): bf16 (its default), q8_0, q4_0 (nemochonk_family.KV_FORMATS), for the community GGUF engine only,
# which Strata 0.2.36 no longer runs (GGUF_UNSUPPORTED_WORDS); since Strata 0.2.47 for the builds it offers too, which run on ncx, and
# there also fp8 (runner.py apply_nemochonk_choices(); before, it dropped --kv). Its default is said as "auto" (to_flags).
# Muse-Glimmer 1.5 30B
# (Strata 0.2.38): glimmer_family.KV_FORMATS; its default "auto" follows the card and is always passed (to_flags).
# DeepSeek-V4.1-Flash-1214 (Strata 0.2.39): none, its engine has no --kv.
OWN_KV_FORMATS = {
    "inkling-2-mini": ("fp16", "fp8", "k8v8", "k8v4"),
    "qwen36": ("fp16", "fp8"),
    "ornith": ("fp16", "fp8"),
    "hy4-flash": ("int8", "fp16"),
    "qwen4-35b-a3b": ("int8", "fp16", "k8v4", "q4_0", "fp8"),
    "ling-3.2-air": (),
    "nemochonk": ("bf16", "q8_0", "q4_0", "fp8"),
    "glimmer": ("auto", "fp16", "q8_0", "q5_0", "q4_1", "nvfp4", "q4_0"),
    "deepseek41": (),
}
# Hy4.0's builds (.strata, Strata 0.2.18 to 0.2.42): no longer downloadable, but files on disk still run, on the rules of
# their own engine. Every other version of the family is a Hy4.1-Flash GGUF build (Strata 0.2.43).
HY4 = "hy4-flash"
HY4_STRATA_BUILDS = frozenset({"SQ-64", "SQ-96", "SQ-128"})
VISION_MODES = ("off", "on", "gpu", "cpu")
MTP_MODES = ("", "on", "off", "auto")
ROLES = ("main", "helper", "off")
RAM_MODES = ("normal", "resident-experts", "budget", "mmap-experts")

# Families with an engine program and .strata files of their own (Strata 0.2.18 and later; runner.py and setup.py
# name them the same way). Their engines take no KV format, RAM mode, VRAM reserve or draft layer, and refuse flags
# they do not know (serve/hy4_kind.py), so to_flags() leaves those out. Pictures are on or off, and the drafter
# is switched off with `--drafting off` (without it Hy4-Flash drafts, Inkling-2-Mini measures first, Strata 0.2.21;
# Inkling-2-Mini's drafter is DFlash 2 since Strata 0.2.23).
# Ling-3.2-Air (Strata 0.2.25) and Qwen4-35B-A3B (0.2.26) are such families too, but their drafter is an MTP sidecar
# file switched with `--mtp auto|on|off` (auto, the default, lets the engine decide at the start; runner.py reads
# s.mtp for them, not --drafting).
# NemoChonk-Nano-95B-A7B (Strata 0.2.35) too: its drafter is the DMTP5 file, switched with `--mtp on|off` (runner.py
# reads s.mtp; no auto). Since Strata 0.2.36 on by default on the cards that draft with it (nemochonk_family.
# default_dmtp5, the probe's dmtp5_default); setup then fetches the 1 GB file with the model.
# Muse-Glimmer 1.5 30B (Strata 0.2.38) too, with .gguf files: a dense model, its drafter is the DFlash-2 file, switched
# with `--mtp on|off` (no auto; Strata's default follows the card, glimmer_fit.plan).
# DeepSeek-V4.1-Flash-1214 (Strata 0.2.39) too, with .gguf files: its drafter is the DSpark-3 file, on by default and
# switched off with `--drafting off` (serve/dsv41_kind.py); setup fetches the file either way.
NATIVE_FAMILIES = frozenset({"hy4-flash", "inkling-2-mini", "ling-3.2-air", "qwen4-35b-a3b", "nemochonk", "glimmer",
                             "deepseek41"})
LING = "ling-3.2-air"
QWEN4 = "qwen4-35b-a3b"
NEMOCHONK = "nemochonk"
GLIMMER = "glimmer"
DSV41 = "deepseek41"
MTP_SIDECAR_FAMILIES = frozenset({LING, QWEN4})
MTP_FLAG_FAMILIES = MTP_SIDECAR_FAMILIES | {NEMOCHONK, GLIMMER}  # the native families whose drafter `--mtp` switches
# Native families whose picture reader runs where the person says (`--vision gpu|cpu`): NemoChonk-Nano-95B-A7B
# (Strata 0.2.35 already, nemochonk_fit.vision_device "the person's word wins"; 0.2.36 adds the alias --vision-mode).
# Muse-Glimmer 1.5 30B (0.2.38): the same words (glimmer_family.vision_device). Ling-3.2-Air: the engine's
# --vision-device (runner.py derive_config, setup.py ling32_vision_choice). The others take pictures on or off only.
READER_CHOICE_FAMILIES = frozenset({LING, NEMOCHONK, GLIMMER})
# Inkling-2-Mini serves 1 to 64 requests at once (strata_control/inkling_fit.py, MAX_PARALLEL); Ling-3.2-Air one
# (strata_cli/launch/settings.py max_parallel); Qwen4-35B-A3B up to 8 (qwen4_family.MAIN_PARALLEL_MAX: its .strata
# builds on the main engine, NVIDIA since Strata 0.2.32, AMD since 0.2.34, which dropped strata-q4-lite; the form takes it
# from the catalog row's parallel_max; for the GGUF builds Strata warns and runs one at a time); NemoChonk-Nano-95B-A7B
# up to 4 since Strata 0.2.48 (nemochonk_family.PARALLEL_MAX), on one NVIDIA card with a growing context cache only
# (settings.py check_parallel(); the catalog row's parallel_max says 1 elsewhere); Muse-Glimmer 1.5 30B up to 64 (glimmer_family.PARALLEL_MAX),
# on AMD only on one card (to_flags()); DeepSeek-V4.1-Flash-1214 one:
# its engine takes up to 8 since Strata 0.2.41 (dsv41_family.PARALLEL_MAX), but setup still plans the memory for one
# (runner.py setup_args), so the form offers none; the others up to 8.
# Hy4.1-Flash up to 16 (hy4_gguf.MAX_PARALLEL), one by default.
MAX_PARALLEL = {HY4: 16, "inkling-2-mini": 64, LING: 1, QWEN4: 8, NEMOCHONK: 4, GLIMMER: 64, DSV41: 1}

# Options of one family only (`strata launch` flags, strata_cli/launch/cmd.py, Strata 0.2.27). "" or 0 means Strata's
# choice: the flag is left out. Ling-3.2-Air: --thinking, --tier, --vram-budget-gib, --ram-budget-gib, --turbo-ssd,
# --expert-skip, --cpu-coexec. Qwen4-35B-A3B: --effort, --ple, --loop (--ple default|bf16 since 0.2.32 for the K-quant
# builds and GSQ-RCO-IQ3_S, qwen4_family.gguf_ple_options; q4|q8 for the .strata builds). NemoChonk-Nano-95B-A7B
# (Strata 0.2.35): --effort (off/low/high/xhigh; Strata turns xhigh into the model's "max", nemochonk_family.REASONING_ALIASES).
# Its --tier is left out: the engine (ncx) plans the tiers itself, for the .strata and the GSQ-RCO GGUF builds.
# Muse-Glimmer 1.5 30B (Strata 0.2.38): --effort low|medium|high|xhigh; Strata reads "off" as low, so it is not offered.
# DeepSeek-V4.1-Flash-1214 (0.2.41): none; `strata launch` takes --effort but does not pass it on for this family.
# An option can belong to several families (effort). The drafter (--drafting) is offered to two families, so it has its
# own table below.
THINKING_MODES = ("", "on", "off")
TIER_MODES = ("", "A", "B", "C")
TURBO_SSD_MODES = ("", "on")
EXPERT_SKIP_MODES = ("", "off", "medium")
EFFORT_MODES = ("", "off", "low", "high", "xhigh")
# Strata 0.2.45 (strata_cli/launch/cmd.py). --kv-resident: how much of the context cache stays on the card, the rest in RAM
# ("off": all of it on the card; runner.py passes it on for Qwen4, NemoChonk and Hy4.1-Flash). --kv-grow / --no-kv-grow: the
# cache takes VRAM only as the context fills (Qwen4, NemoChonk). --vision-tokens: the most tokens one picture becomes, for
# the models with a separate picture reader (run config "vision": Flash-Next, Qwen3.6/Ornith, Qwen4).
KV_RESIDENT_MODES = ("", "off", "16k", "32k", "48k", "64k", "128k")
KV_GROW_MODES = ("", "on", "off")
MAX_VISION_TOKENS = 16384
# Strata 0.2.49 --tp: two NVIDIA cards compute every layer together (tensor parallelism). "" = the engine's own rule: it does so by
# itself on two equal cards only, and NemoChonk not at all, because Strata starts it with the second card as helper.
TP_MODES = ("", "on", "off")
GLIMMER_EFFORT_MODES = ("", "low", "medium", "high", "xhigh")
PLE_MODES = ("", "q4", "q8", "default", "bf16")
LOOP_MODES = ("", "on", "off")
FAMILY_OPTIONS = {
    LING: ("thinking", "tier", "ling_vram_budget_gib", "ling_ram_budget_gib", "turbo_ssd", "expert_skip", "cpu_coexec"),
    QWEN4: ("effort", "ple", "loop", "kv_resident", "kv_grow", "tp"),
    NEMOCHONK: ("effort", "kv_resident", "kv_grow", "tp", "nemochonk_ram_budget_gib"),   # the budget: Strata 0.2.49
    GLIMMER: ("effort", "tp"),
    # Hy4.1-Flash (0.2.43): --resident-experts / --no-resident-experts, --expert-vram, --draft-tokens; 0.2.45: --effort
    # (hy4_flash.reasoning_level: off and high for every build, low and max for AngelSlim's only), --kv-resident
    # 0.2.47: --engram-quant, the Engram table of the GSQ-RCO builds
    HY4: ("effort", "kv_resident", "hy4_resident_experts", "hy4_expert_vram_gib", "hy4_draft_tokens", "hy4_engram"),
}
HY4_ENGRAM_MODES = ("", "bf16", "iq4_nl")   # setup.py --engram-quant; Strata's default is bf16
HY4_SMALL_ENGRAM = "Hy4.1-flash-Engram-IQ4_NL.gguf"   # hy4_gguf.GSQ_RCO_ENGRAM_IQ4_FILE
FAMILY_TITLES = {HY4: "Hy4.1-Flash", LING: "Ling-3.2-Air", QWEN4: "Qwen4-35B-A3B", NEMOCHONK: "NemoChonk-Nano-95B-A7B",
                 GLIMMER: "Muse-Glimmer 1.5 30B"}
# `strata launch --drafting` (strata_cli/launch/settings.py DRAFTING_MODES), offered per family. "" = Strata's choice.
# Qwen4-35B-A3B (0.2.29): dflash2 instead of the MTP file, NVIDIA RTX 20 and newer (qwen4_family.dflash2_ready).
# Qwen3.8-Flash-Next Coder (0.2.32, drafting.NAMED_ONLY_FAMILIES): Auto starts DFlash2 on RTX 4090 and RTX 50
# (drafting.AUTO_DFLASH2_NAMED) and the draft layer elsewhere; mtp or dflash2 by name. "Off" is the draft layer field
# (mtp off), so the two are not set against each other.
CODER = "coder"
# Hy4.1-Flash (0.2.43): DFly2.1 (a file beside the model) by default, or the draft layer built into the model (mtp).
DRAFTING_MODES = {QWEN4: ("", "dflash2"), CODER: ("", "mtp", "dflash2"), HY4: ("", "mtp")}
DEFAULT_MAX_PARALLEL = 8

MODEL_SIZE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}")
FAMILY = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}")
CONTEXT = re.compile(r"[0-9]{1,8}|[0-9]{1,5}[kKmM]")
SET_ENTRY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(=[^\s\x00-\x1f\x7f]*)?")
MAX_SET_ENTRIES = 32
MAX_NOTES = 2000

ONE_CARD_REQUESTS = "parallel must be 0 or 1 with two cards: this model's engine takes several requests at once on one card only."

# Settings the form or the launcher set themselves. In the free --set list they would undo the single
# RAM-mode choice, or fight the host, port and parallel overrides Strata writes into the profile
# (runner.py, ensure_profile(), v0.2.9), which the API-port placeholder relies on.
MANAGED_SET_NAMES = frozenset({
    "resident-experts", "resident-budget-gib", "mmap-experts", "vram-reserve-mib", "vram-reserve-later-mib",
    "host", "port", "parallel", "gpu", "gpu-roles", "api-key", "vision", "mtp", "kv", "max-context",
})
# The same for one family: to_flags() sets these itself.
FAMILY_SET_NAMES = {GLIMMER: frozenset({"gpus"}), DSV41: frozenset({"gpus"})}


@dataclass
class ModelConfig:
    model: str = ""
    family: str = ""
    model_path: str = ""
    context: str = "32k"
    kv: str = "int8"
    vision: str = "off"
    mtp: str = ""
    parallel: int = 0  # 0: Strata fits it to the cards
    gpu_roles: str = ""
    ram_mode: str = "normal"
    ram_budget_gib: int = 0
    vram_reserve_mib: int | None = None
    vram_reserve_later_mib: int | None = None
    extra_set: list[str] = field(default_factory=list)
    notes: str = ""
    # Ling-3.2-Air only (FAMILY_OPTIONS)
    thinking: str = ""
    tier: str = ""
    ling_vram_budget_gib: int = 0
    ling_ram_budget_gib: int = 0
    turbo_ssd: str = ""
    expert_skip: str = ""
    cpu_coexec: int = 0
    # Qwen4-35B-A3B, NemoChonk-Nano-95B-A7B, Hy4.1-Flash and Muse-Glimmer 1.5 30B (effort only)
    effort: str = ""
    kv_resident: str = ""
    kv_grow: str = ""
    drafting: str = ""
    ple: str = ""
    loop: str = ""
    # Hy4.1-Flash only
    hy4_resident_experts: str = ""
    hy4_expert_vram_gib: int = 0
    hy4_draft_tokens: int = 0
    hy4_engram: str = ""   # its GSQ-RCO builds only
    # Two NVIDIA cards together: Qwen4, NemoChonk, Muse-Glimmer
    tp: str = ""
    # NemoChonk-Nano-95B-A7B only
    nemochonk_ram_budget_gib: int = 0
    # The models with a separate picture reader (takes_vision_tokens); 0: Strata's choice
    vision_tokens: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


class ConfigError(ValueError):
    """A setting the UI or a hand-edited file got wrong, with a message for the UI."""


def from_dict(data: dict, model_path_roots: tuple[Path, ...]) -> ModelConfig:
    """Build and validate a config from JSON (the form) or TOML (the file). Unknown keys are refused."""
    if not isinstance(data, dict):
        raise ConfigError("Settings must be an object.")
    known = {f.name for f in fields(ModelConfig)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ConfigError(f"Unknown settings: {', '.join(unknown)}.")
    cfg = ModelConfig()
    for name in known:
        if name in data:
            setattr(cfg, name, data[name])
    _validate(cfg, model_path_roots)
    return cfg


def _validate(cfg: ModelConfig, roots: tuple[Path, ...]) -> None:
    for name in ("model", "family", "model_path", "context", "kv", "vision", "mtp", "gpu_roles", "ram_mode", "notes",
                 "thinking", "tier", "turbo_ssd", "expert_skip", "effort", "drafting", "ple", "loop", "hy4_resident_experts",
                 "kv_resident", "kv_grow", "hy4_engram", "tp"):
        value = getattr(cfg, name)
        if not isinstance(value, str):
            raise ConfigError(f"{name} must be text.")
        setattr(cfg, name, value.strip() if name != "notes" else value)
    for name in ("parallel", "ram_budget_gib", "ling_vram_budget_gib", "ling_ram_budget_gib", "cpu_coexec",
                 "hy4_expert_vram_gib", "hy4_draft_tokens", "vision_tokens", "nemochonk_ram_budget_gib"):
        if not _is_int(getattr(cfg, name)):
            raise ConfigError(f"{name} must be a whole number.")
    for name in ("vram_reserve_mib", "vram_reserve_later_mib"):
        value = getattr(cfg, name)
        if value is not None and not _is_int(value):
            raise ConfigError(f"{name} must be a whole number or empty.")

    if not cfg.model and not cfg.model_path:
        raise ConfigError("Set a version (e.g. Q2_0) or a folder with your own model files.")
    if cfg.model and not MODEL_SIZE.fullmatch(cfg.model):
        raise ConfigError(f"{cfg.model!r} is not a version: letters, digits, '_', '.', '-'.")
    if cfg.family and not FAMILY.fullmatch(cfg.family):
        raise ConfigError(f"{cfg.family!r} is not a model family: lowercase letters, digits, '_', '.', '-'.")
    if cfg.model_path:
        cfg.model_path = str(_inside_roots(cfg.model_path, roots))
    if not CONTEXT.fullmatch(cfg.context):
        raise ConfigError(f"{cfg.context!r} is not a context size: e.g. 32k, 128k, 1m or a number of tokens.")
    own_kv = own_kv_formats(cfg)
    _one_of("kv", cfg.kv, KV_FORMATS if own_kv is None else ("",) + own_kv + KV_FORMATS)
    _one_of("vision", cfg.vision, VISION_MODES)
    _one_of("mtp", cfg.mtp, MTP_MODES)
    if cfg.mtp == "auto" and cfg.family not in MTP_SIDECAR_FAMILIES:
        raise ConfigError("mtp 'auto' is only for Ling-3.2-Air and Qwen4-35B-A3B; leave it empty for Strata's choice.")
    _family_options(cfg)
    _one_of("ram_mode", cfg.ram_mode, RAM_MODES)
    top = MAX_PARALLEL.get(cfg.family, DEFAULT_MAX_PARALLEL)
    if not 0 <= cfg.parallel <= top:
        raise ConfigError(f"parallel must be 0 (fit to the cards) or 1 to {top}.")
    if cfg.family in NATIVE_FAMILIES - READER_CHOICE_FAMILIES and not is_hy41(cfg) and cfg.vision not in ("off", "on"):
        raise ConfigError("vision must be 'off' or 'on' for this model: its engine has its own picture reader.")
    if cfg.ram_mode == "budget":
        if not 1 <= cfg.ram_budget_gib <= 4096:
            raise ConfigError("The RAM budget must be 1 to 4096 GiB.")
    for name in ("vram_reserve_mib", "vram_reserve_later_mib"):
        value = getattr(cfg, name)
        if value is not None and not 0 <= value <= 262144:
            raise ConfigError(f"{name} must be 0 to 262144 MiB.")
    cfg.gpu_roles = normalize_roles(cfg.gpu_roles)
    if cfg.family == NEMOCHONK and cfg.parallel > 1 and cards_in_use(cfg.gpu_roles) > 1:
        raise ConfigError(ONE_CARD_REQUESTS)   # Muse-Glimmer: on AMD only, to_flags()
    if cfg.tp == "on":
        if cfg.parallel > 1:
            raise ConfigError("parallel must be 0 or 1 with tensor parallelism: the two cards then work on one request together.")
        if cfg.gpu_roles and cards_in_use(cfg.gpu_roles) != 2:
            raise ConfigError("tp needs exactly two cards: switch on two in the section Cards, or set Tensor parallelism to Strata's choice.")
        if cfg.loop == "on":
            raise ConfigError("tp does not go together with Loop: set one of the two to Strata's choice.")
    if cfg.family == NEMOCHONK and cfg.parallel > 1 and (cfg.kv_grow == "off" or cfg.kv_resident not in ("", "off")):
        raise ConfigError("parallel must be 0 or 1 with these settings: for several requests at once this model needs the growing context "
                          "cache on the card. Under Advanced leave 'Growing context cache' on Strata's choice or on, and 'Context cache on the card' empty.")
    if not isinstance(cfg.extra_set, list) or not all(isinstance(x, str) for x in cfg.extra_set):
        raise ConfigError("extra_set must be a list of KEY=VALUE texts.")
    cfg.extra_set = [x.strip() for x in cfg.extra_set if x.strip()]
    if len(cfg.extra_set) > MAX_SET_ENTRIES:
        raise ConfigError(f"At most {MAX_SET_ENTRIES} advanced settings.")
    for entry in cfg.extra_set:
        if not SET_ENTRY.fullmatch(entry):
            raise ConfigError(f"{entry!r} is not KEY=VALUE (no spaces, the key made of letters, digits, '_', '.', '-').")
        key = entry.split("=", 1)[0].lstrip("-").lower().replace("_", "-")
        if key in MANAGED_SET_NAMES or key in FAMILY_SET_NAMES.get(cfg.family, ()):
            raise ConfigError(f"{key} is set by the form or the launcher, not in the advanced list.")
    if len(cfg.notes) > MAX_NOTES:
        raise ConfigError(f"Notes are limited to {MAX_NOTES} characters.")


def _family_options(cfg: ModelConfig) -> None:
    """The options of one family: valid values, and empty for every other family."""
    _one_of("thinking", cfg.thinking, THINKING_MODES)
    cfg.tier = cfg.tier.upper()
    _one_of("tier", cfg.tier, TIER_MODES)
    _one_of("turbo_ssd", cfg.turbo_ssd, TURBO_SSD_MODES)
    _one_of("expert_skip", cfg.expert_skip, EXPERT_SKIP_MODES)
    _one_of("effort", cfg.effort, GLIMMER_EFFORT_MODES if cfg.family == GLIMMER else EFFORT_MODES)
    if cfg.drafting:
        if cfg.family not in DRAFTING_MODES:
            raise ConfigError("drafting is only for Qwen4-35B-A3B, Hy4.1-Flash and the Qwen3.8-Flash-Next Coder; leave it empty for this model.")
        _one_of("drafting", cfg.drafting, DRAFTING_MODES[cfg.family])
        if cfg.family == CODER and cfg.mtp == "off":
            raise ConfigError("The draft layer is off, so there is no drafter to choose: leave the drafter empty or turn the draft layer on.")
        if cfg.family == HY4 and cfg.mtp == "off":
            raise ConfigError("Drafting is off, so there is no drafter to choose: leave the drafter empty or turn drafting on.")
    _one_of("ple", cfg.ple, PLE_MODES)
    _one_of("kv_resident", cfg.kv_resident, KV_RESIDENT_MODES)
    _one_of("kv_grow", cfg.kv_grow, KV_GROW_MODES)
    if not 0 <= cfg.vision_tokens <= MAX_VISION_TOKENS:
        raise ConfigError(f"vision_tokens must be 0 (Strata's choice) or 1 to {MAX_VISION_TOKENS}.")
    if cfg.vision_tokens and not takes_vision_tokens(cfg):
        raise ConfigError("vision_tokens is not for this model: its engine has its own picture reader; leave it 0.")
    _one_of("loop", cfg.loop, LOOP_MODES)
    _one_of("tp", cfg.tp, TP_MODES)
    for name in ("ling_vram_budget_gib", "ling_ram_budget_gib", "nemochonk_ram_budget_gib"):
        if not 0 <= getattr(cfg, name) <= 4096:
            raise ConfigError(f"{name} must be 0 (Strata's choice) or 1 to 4096 GiB.")
    _one_of("hy4_resident_experts", cfg.hy4_resident_experts, ("", "on", "off"))
    if not 0 <= cfg.hy4_expert_vram_gib <= 4096:
        raise ConfigError("hy4_expert_vram_gib must be 0 (Strata's choice) or 1 to 4096 GiB.")
    if not 0 <= cfg.hy4_draft_tokens <= 7:
        raise ConfigError("hy4_draft_tokens must be 0 (Strata's choice) or 1 to 7.")
    _one_of("hy4_engram", cfg.hy4_engram, HY4_ENGRAM_MODES)
    if cfg.hy4_engram and (cfg.model_path or not is_gsq_rco(cfg)):
        raise ConfigError("hy4_engram is only for the GSQ-RCO builds of Hy4.1-Flash that Strata downloads; leave it empty for this model.")
    if cfg.family == HY4 and not is_hy41(cfg) and (cfg.drafting or any(getattr(cfg, n) for n in FAMILY_OPTIONS[HY4])):
        raise ConfigError(f"The drafter, effort, cache and expert options are for Hy4.1-Flash only; leave them empty for {cfg.model}.")
    if not 0 <= cfg.cpu_coexec <= 64:
        raise ConfigError("cpu_coexec must be 0 (off) or 1 to 64 threads.")
    owners: dict[str, list[str]] = {}
    for family, names in FAMILY_OPTIONS.items():
        for name in names:
            owners.setdefault(name, []).append(family)
    for name, families in owners.items():
        if cfg.family not in families and getattr(cfg, name):
            titles = ", ".join(FAMILY_TITLES[f] for f in families[:-1])
            titles = f"{titles} and {FAMILY_TITLES[families[-1]]}" if titles else FAMILY_TITLES[families[-1]]
            raise ConfigError(f"{name} is only for {titles}; leave it empty for this model.")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _one_of(name: str, value: str, allowed: tuple[str, ...]) -> None:
    if value not in allowed:
        shown = ", ".join(repr(a) for a in allowed)
        raise ConfigError(f"{name} must be one of {shown}.")


def _inside_roots(raw: str, roots: tuple[Path, ...]) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        raise ConfigError("The model folder must be an absolute path inside the container, e.g. /data/gguf/IQ3_S.")
    resolved = Path(os.path.realpath(path))
    for root in roots:
        root_real = Path(os.path.realpath(root))
        if resolved == root_real or root_real in resolved.parents:
            return resolved
    shown = ", ".join(str(r) for r in roots)
    raise ConfigError(f"The model folder must be inside {shown}.")


def normalize_roles(text: str) -> str:
    """"0=main, 1=helper" -> "0=main,1=helper". Empty means the engine's choice. Exactly one main."""
    if not text:
        return ""
    seen: dict[int, str] = {}
    for part in text.split(","):
        index, sep, role = part.strip().partition("=")
        index, role = index.strip(), role.strip().lower()
        if not sep or not index.isdigit() or role not in ROLES:
            raise ConfigError(f"{part.strip()!r} is not a card role: use e.g. 0=main,1=helper (main, helper or off).")
        if int(index) in seen:
            raise ConfigError(f"Card {index} has two roles.")
        seen[int(index)] = role
    mains = [i for i, r in seen.items() if r == "main"]
    if len(mains) != 1:
        raise ConfigError("Give exactly one card the role main.")
    return ",".join(f"{i}={r}" for i, r in sorted(seen.items()))


def is_hy41(cfg: ModelConfig) -> bool:
    """A Hy4.1-Flash GGUF build (Strata 0.2.43), not one of Hy4.0's .strata builds."""
    return cfg.family == HY4 and cfg.model.upper() not in HY4_STRATA_BUILDS


def is_gsq_rco(cfg: ModelConfig) -> bool:
    """ISTA-DASLab's builds of Hy4.1-Flash (0.2.45): one file, with an Engram table all of them share."""
    return cfg.family == HY4 and cfg.model.upper().startswith("GSQ-RCO-")


def kv_resident_tokens(value: str) -> int:
    """"32k" -> 32768, "off" -> 0 (all of the context cache on the card)."""
    return 0 if value == "off" else int(value[:-1]) * 1024


def takes_vision_tokens(cfg: ModelConfig) -> bool:
    """`--vision-tokens` (Strata 0.2.45) reaches the picture reader of this family (runner.py derive_config, setup.py)."""
    return cfg.family not in NATIVE_FAMILIES or cfg.family == QWEN4


def own_kv_formats(cfg: ModelConfig) -> tuple[str, ...] | None:
    """The family's own KV formats (OWN_KV_FORMATS); None for the families on Flash-Next's engine."""
    if cfg.family == HY4 and not is_hy41(cfg):
        return ()
    return OWN_KV_FORMATS.get(cfg.family)


def main_card(roles: str) -> str:
    """The number of the card with the role main, or "" when Strata chooses the cards."""
    return next((part.partition("=")[0] for part in roles.split(",") if part.endswith("=main")), "")


def cards_main_first(roles: str) -> str:
    """The cards that are on as `--gpu` takes them, the main card first ("0=helper,1=main" -> "1,0"); "" without roles."""
    helpers = [part.partition("=")[0] for part in roles.split(",") if part.endswith("=helper")]
    return ",".join([main_card(roles), *helpers]) if main_card(roles) else ""


def hy41_setup_flags(cfg: ModelConfig) -> list[str]:
    """What Strata's setup needs to download a Hy4.1-Flash build for this config (setup.py install_hy4_flash_gguf). The
    settings of the start itself come with the launch after it, the second card too: setup plans for one."""
    flags = ["--family", cfg.family, "--model", cfg.model, "--vision", "no" if cfg.vision == "off" else "yes"]
    if cfg.mtp == "off":
        flags += ["--mtp", "off"]   # setup then leaves the DFly2.1 file out
    if main_card(cfg.gpu_roles):
        flags += ["--gpu", main_card(cfg.gpu_roles)]
    if cfg.hy4_engram:
        flags += ["--engram-quant", cfg.hy4_engram]
    return flags


def context_tokens(text: str) -> int:
    """"32k" -> 32768, "1m" -> 1048576, "4096" -> 4096."""
    unit = {"k": 1024, "m": 1024 ** 2}.get(text[-1:].lower())
    return int(text[:-1]) * unit if unit else int(text)


def setup_flags(cfg: ModelConfig) -> list[str]:
    """What Strata's setup needs to download the build of this config without starting it: the choices that decide which
    files are fetched and what is prepared, as `strata launch` hands them on (runner.py setup_args(), vision_word(),
    Strata 0.2.46). Everything about the start itself comes with the load. Not told, as in Strata: Qwen4's DFlash2
    drafter, which only a load fetches."""
    if is_hy41(cfg):
        return hy41_setup_flags(cfg)
    flash = cfg.family not in NATIVE_FAMILIES and cfg.family not in OWN_KV_FORMATS   # the editions on Flash-Next's engine
    device_told = cfg.family not in NATIVE_FAMILIES or cfg.family in (LING, NEMOCHONK, GLIMMER, QWEN4)
    vision = "no" if cfg.vision == "off" else cfg.vision if cfg.vision in ("gpu", "cpu") and device_told else "yes"
    flags = ["--family", cfg.family, "--model", cfg.model, "--context", str(context_tokens(cfg.context)), "--vision", vision]
    if cfg.vision_tokens and cfg.vision != "off":
        flags += ["--vision-tokens", str(cfg.vision_tokens)]
    own_kv = own_kv_formats(cfg)
    if (own_kv is None or cfg.kv in own_kv) and not (cfg.family == NEMOCHONK and cfg.kv == "fp8"):   # runner.py: only at the start
        flags += ["--kv", cfg.kv]
    if cfg.family in MTP_FLAG_FAMILIES or cfg.family not in NATIVE_FAMILIES:
        if cfg.mtp in ("on", "off") and not drafter_not_used(cfg):
            flags += ["--mtp", cfg.mtp]
    elif cfg.family == "inkling-2-mini" and cfg.mtp == "off":
        flags += ["--drafter", "off"]
    if flash and cfg.drafting == "dflash2" and cfg.mtp != "off":
        flags += ["--drafter", "dflash2"]
    if cfg.family in ("qwen", CODER):
        flags += ["--experimental-speed-projection", "off"]
    if cfg.family in ("inkling-2-mini", GLIMMER, NEMOCHONK) and cfg.parallel > 1:
        flags += ["--parallel", str(cfg.parallel)]
    if cfg.family == QWEN4:
        flags += [part for name in ("ple", "loop") if getattr(cfg, name) for part in (f"--{name}", getattr(cfg, name))]
    if cfg.family == GLIMMER and cfg.effort:
        flags += ["--effort", cfg.effort]
    if cfg.gpu_roles:
        flags += ["--gpu-roles", cfg.gpu_roles]
    return flags


def drafter_not_used(cfg: ModelConfig) -> bool:
    """NemoChonk with several requests at once (Strata 0.2.48): the engine runs without the drafter and setup does not fetch its file.
    "on" is then not passed on: `strata launch` would run setup again at every load, looking for that file."""
    return cfg.family == NEMOCHONK and cfg.parallel > 1 and cfg.mtp == "on"


def one_card_requests(cfg: ModelConfig) -> bool:
    """NemoChonk with several requests at once on a chosen card. Works around a Strata bug (0.2.48, run with its own function):
    settings.py check_parallel() counts every card of the computer and not the roles, so with a second card switched off it still
    refuses ("supports up to 1 concurrent requests"). With --gpu N it counts right."""
    return cfg.family == NEMOCHONK and cfg.parallel > 1 and bool(main_card(cfg.gpu_roles))


def cards_in_use(roles: str) -> int:
    """How many cards the roles switch on (main and helpers); 0 when Strata chooses the cards."""
    return sum(1 for part in roles.split(",") if part and not part.endswith("=off"))


def to_flags(cfg: ModelConfig, backend: str = "cuda") -> list[str]:
    """`strata launch` flags for this config. The fixed flags (port, access, preset) come from the launcher."""
    if cfg.family == GLIMMER and cfg.parallel > 1 and cards_in_use(cfg.gpu_roles) > 1 and backend != "cuda":
        raise ConfigError(ONE_CARD_REQUESTS)   # since Strata 0.2.49 the NVIDIA engine takes them on several cards, too
    flags: list[str] = []
    if cfg.model:
        flags += ["--model", cfg.model]
    if cfg.family:
        flags += ["--family", cfg.family]
    if cfg.model_path:
        # Hy4.1-Flash: its first file. In a folder that also holds the drafter Strata sees two models (hy4_flash.model_file())
        first = hy41_first_shard(Path(cfg.model_path)) if is_hy41(cfg) else None
        flags += ["--model-path", str(first or cfg.model_path)]
    native = cfg.family in NATIVE_FAMILIES
    flags += ["--context", cfg.context]
    own_kv = own_kv_formats(cfg)
    if own_kv is None:
        flags += ["--kv", cfg.kv]
    elif cfg.kv in own_kv:
        flags += ["--kv", cfg.kv]  # else Strata's default for this family
    elif cfg.family == GLIMMER:
        # setup writes the format into the build's run config and a launch without --kv keeps the last one, so
        # Strata's default is said by its name
        flags += ["--kv", "auto"]
    elif cfg.family == NEMOCHONK:
        # the same since Strata 0.2.48 (nemochonk_fit.launch_plan()); "auto" takes the format out again (runner.py
        # apply_nemochonk_choices()), and the engine picks: bf16, a smaller one when the memory is tight
        flags += ["--kv", "auto"]
    flags += ["--vision", cfg.vision]  # always explicit, the defaults disagree (IMPLEMENTATION.md, 5.11)
    if cfg.vision_tokens and cfg.vision != "off":
        flags += ["--vision-tokens", str(cfg.vision_tokens)]
    if cfg.family in MTP_FLAG_FAMILIES:
        if cfg.mtp and not drafter_not_used(cfg):
            flags += ["--mtp", cfg.mtp]  # the MTP sidecar file, NemoChonk's DMTP5 file; else Strata's default
    elif native and cfg.mtp == "off":
        flags += ["--drafting", "off"]  # the drafter (DFly2, DFlash 2); else Strata's default (inkling_kind.wants_drafter)
    elif cfg.mtp and not native:
        flags += ["--mtp", cfg.mtp]
    if cfg.parallel:
        flags += ["--parallel", str(cfg.parallel)]
    elif cfg.family in (GLIMMER, NEMOCHONK) or (cfg.tp == "on" and backend == "cuda"):   # Qwen4: Strata may choose more than one, and then no tp
        flags += ["--parallel", "1"]  # Strata's default (DEFAULT_PARALLEL); without the flag the last number stays, as with --kv
    elif cfg.family == DSV41:
        # without the flag `strata launch` fills in a number by the card's VRAM (settings.py fit_parallel: 3 on 24 GB),
        # and since Strata 0.2.41 this engine takes it
        flags += ["--parallel", "1"]
    if is_hy41(cfg):
        # The one exception to "roles only" (user, 2026-12-26): Strata refused roles for this engine up to 0.2.46 (0.2.47 turns
        # them into the same list) and wants --gpu N or, since 0.2.45, --gpu N,M: the main card, then the one that lends its VRAM (strata_control/hy4_flash.py defaults())
        if cfg.gpu_roles:
            flags += ["--gpu", cards_main_first(cfg.gpu_roles)]
    elif one_card_requests(cfg):
        flags += ["--gpu", main_card(cfg.gpu_roles)]
    elif cfg.gpu_roles:
        flags += ["--gpu-roles", cfg.gpu_roles]  # roles only, never --gpu (IMPLEMENTATION.md, 5.2)
    if not native:  # these engines have no RAM mode and no VRAM reserve
        if cfg.ram_mode == "resident-experts":   # the budget goes another way: preset_extra()
            flags += ["--set", "resident-experts="]
        elif cfg.ram_mode == "mmap-experts":
            flags += ["--set", "mmap-experts="]
        if cfg.vram_reserve_mib is not None:
            flags += ["--set", f"vram-reserve-mib={cfg.vram_reserve_mib}"]
        if cfg.vram_reserve_later_mib is not None:
            flags += ["--set", f"vram-reserve-later-mib={cfg.vram_reserve_later_mib}"]
    elif cfg.family == NEMOCHONK and cfg.vram_reserve_mib is not None:
        # "GPU memory for other apps" (Strata 0.2.35, serve/nemochonk_kind.py memory_args): kept free on each card the
        # engine uses (--vram-gib, --vram-gib1); without it the engine fills the card up to its own small margin
        flags += ["--set", f"vram-reserve-mib={cfg.vram_reserve_mib}"]
    elif cfg.family == GLIMMER:
        # Strata 0.2.49 (serve/muse_kind.py vram_reserve_args()); its AMD engine reads the number and does nothing with it
        if cfg.vram_reserve_mib is not None and backend == "cuda":
            flags += ["--set", f"vram-reserve-mib={cfg.vram_reserve_mib}"]
        # Works around a Strata bug (0.2.38, read in its source): only setup writes the engine's --gpus, from the cards
        # of the install; a launch with other cards leaves it (runner.py apply_cards). One card then fails with "Requested
        # --gpus 2", two run on the helper alone. The engine takes up to 8 on NVIDIA since 0.2.49, else two (IMPLEMENTATION.md, section 6).
        if cfg.gpu_roles:
            flags += ["--set", f"gpus={min(cards_in_use(cfg.gpu_roles), 8 if backend == 'cuda' else 2)}"]
    elif cfg.family == DSV41:
        # Works around a Strata bug (0.2.40, read in its source): --gpus stays as setup wrote it, like Muse-Glimmer's; here
        # it is a list of the visible cards, counted from 0 (IMPLEMENTATION.md, section 6).
        if cfg.gpu_roles:
            flags += ["--set", "gpus=" + ",".join(str(i) for i in range(cards_in_use(cfg.gpu_roles)))]
    flags += _family_flags(cfg)
    if cfg.tp and backend == "cuda":
        flags += ["--tp", cfg.tp]
    past_set = _past_set(cfg)
    for entry in cfg.extra_set:
        if entry not in past_set:
            flags += ["--set", entry]
    return flags


# Engine flags that `strata launch --set` drops since Strata 0.2.47 although the engine takes them (a Strata bug, run with Strata's
# own functions in the image): --set checks the names against the engine's --help, and these are missing there.
OWN_PATH_FAMILIES = frozenset({"qwen36", "ornith"})   # their engine is started by the program whose --help Strata reads


def _past_set(cfg: ModelConfig) -> dict[str, str]:
    """The Advanced lines of this config that `--set` would drop, with the engine's flag."""
    names = {"expert-vram"} if cfg.family in OWN_PATH_FAMILIES else set()
    named = {e: e.partition("=")[0].replace("_", "-") for e in cfg.extra_set}
    return {e: f"--{name}" for e, name in named.items() if name in names}


def preset_extra(cfg: ModelConfig) -> dict[str, str]:
    """The engine flags that go to `strata launch` in a preset file and not as `--set` (launcher.py, _write_extra()): Strata checks
    only the names given with --set (strata_cli/launch/settings.py split_set_flags(), 0.2.47). Empty for most configs."""
    extra = {flag: e.partition("=")[2] for e, flag in _past_set(cfg).items()}
    if cfg.family not in NATIVE_FAMILIES and cfg.ram_mode == "budget":
        extra["--resident-budget-gib"] = str(cfg.ram_budget_gib)
    return extra


def _family_flags(cfg: ModelConfig) -> list[str]:
    """The families' own `strata launch` flags (FAMILY_OPTIONS) and the drafter (DRAFTING_MODES); nothing for an empty option."""
    flags: list[str] = []
    if cfg.family == QWEN4:
        # Works around a Strata bug (0.2.45, seen): `strata launch` takes --kv-resident and --kv-grow for Qwen4 and drops them
        # without a word (runner.py derive_config() does not call apply_choices()); --set reaches the engine
        if cfg.kv_resident:
            flags += ["--set", f"kv-resident={kv_resident_tokens(cfg.kv_resident)}"]
        if cfg.kv_grow:
            flags += ["--set", "kv-grow=" if cfg.kv_grow == "on" else "kv-grow=off"]
        if cfg.kv_grow == "off":
            # On AMD Strata's server puts --kv-grow back for Compact, Balanced and Ultra (serve/qwen4_kind.py extra_args(), 0.2.46,
            # seen). The engine's own switch for the memory it needs then turns it off; only the AMD engine reads this variable.
            flags += ["--set", "STRATA_HIP_VMM=0"]
    else:
        if cfg.kv_resident:
            flags += ["--kv-resident", cfg.kv_resident]
        if cfg.kv_grow:
            flags += ["--kv-grow" if cfg.kv_grow == "on" else "--no-kv-grow"]
    if cfg.drafting and cfg.family in DRAFTING_MODES:
        flags += ["--drafting", cfg.drafting]  # DFlash2 or the draft layer by name; Strata fetches DFlash2's drafter once
    if cfg.family == LING:
        if cfg.thinking:
            flags += ["--thinking", cfg.thinking]
        if cfg.tier:
            flags += ["--tier", cfg.tier]
        if cfg.ling_vram_budget_gib:
            flags += ["--vram-budget-gib", str(cfg.ling_vram_budget_gib)]
        if cfg.ling_ram_budget_gib:
            flags += ["--ram-budget-gib", str(cfg.ling_ram_budget_gib)]
        if cfg.turbo_ssd == "on":
            flags += ["--turbo-ssd"]
        if cfg.expert_skip:
            flags += ["--expert-skip", cfg.expert_skip]
        if cfg.cpu_coexec:
            flags += ["--cpu-coexec", str(cfg.cpu_coexec)]
    elif cfg.family == QWEN4:
        if cfg.effort:
            flags += ["--effort", cfg.effort]
        if cfg.ple:
            flags += ["--ple", cfg.ple]
        if cfg.loop:
            flags += ["--loop", cfg.loop]
    elif cfg.family in (NEMOCHONK, GLIMMER):
        if cfg.effort:
            flags += ["--effort", cfg.effort]
        if cfg.nemochonk_ram_budget_gib:   # NemoChonk only: an upper limit for the RAM its experts may take
            flags += ["--ram-budget-gib", str(cfg.nemochonk_ram_budget_gib)]
    elif is_hy41(cfg):
        if cfg.effort:
            flags += ["--effort", cfg.effort]
        if cfg.hy4_resident_experts:
            flags += ["--resident-experts" if cfg.hy4_resident_experts == "on" else "--no-resident-experts"]
        if cfg.hy4_expert_vram_gib:
            flags += ["--expert-vram", str(cfg.hy4_expert_vram_gib)]
        if cfg.hy4_draft_tokens and cfg.mtp != "off":
            flags += ["--draft-tokens", str(cfg.hy4_draft_tokens)]
        if cfg.hy4_engram == "iq4_nl" and cfg.model_path:   # api._hy41_launch(): the path of the build's file
            # by name: with both tables in the folder Strata takes the big one (hy4_gguf.find_local_engram())
            flags += ["--engram", str(Path(cfg.model_path).parent / HY4_SMALL_ENGRAM)]
    return flags


# ---- files


def dumps(cfg: ModelConfig) -> str:
    """Flat TOML: strings, integers and one list of strings. Unset optional values are left out, and so are the
    options of one family (FAMILY_OPTIONS) while they are empty, so other configs' files do not grow."""
    family_only = {n for names in FAMILY_OPTIONS.values() for n in names} | {"drafting", "vision_tokens"}
    lines = ["# Strata web UI settings for one model. Edit by hand or in the web UI; reload the page after a change."]
    for f in fields(ModelConfig):
        value = getattr(cfg, f.name)
        if value is None or (f.name in family_only and not value):
            continue
        lines.append(f"{f.name} = {_toml_value(value)}")
    return "\n".join(lines) + "\n"


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        raise TypeError("booleans are not used in these files")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _toml_string(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_string(v) for v in value) + "]"
    raise TypeError(f"cannot write {type(value).__name__}")


def _toml_string(text: str) -> str:
    out = []
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def parse_toml(text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"This is not valid TOML: {exc}") from None


class ConfigStore:
    def __init__(self, folder: Path, owner: Owner, model_path_roots: tuple[Path, ...]) -> None:
        self.folder = Path(folder)
        self._owner = owner
        self._roots = model_path_roots

    def path_of(self, name: str) -> Path:
        try:
            check_model_name(name)
        except LaunchError as exc:
            raise ConfigError(str(exc)) from None
        return self.folder / f"{name}.toml"

    def names(self) -> list[str]:
        return [p.stem for p in sorted(self.folder.glob("*.toml")) if _valid_name(p.stem)]

    def invalid_files(self) -> list[str]:
        """TOML files whose name is not a valid model name; the UI lists them so they are not lost."""
        return [p.name for p in sorted(self.folder.glob("*.toml")) if not p.name.startswith(".") and not _valid_name(p.stem)]

    def load(self, name: str) -> ModelConfig:
        path = self.path_of(name)
        text = self.read_text(name)
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path.name} cannot be read: {exc}") from None
        try:
            return from_dict(data, self._roots)
        except ConfigError as exc:
            raise ConfigError(f"{path.name}: {exc}") from None

    def read_text(self, name: str) -> str:
        """The file as it is, also one that is no valid config."""
        path = self.path_of(name)
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise ConfigError(f"There are no settings for {name}.") from None
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"{path.name} cannot be read: {exc}") from None

    def parse(self, text: str) -> ModelConfig:
        """Check a file's text. Raises ConfigError with the reason, for a mistake in the TOML with its line."""
        return from_dict(parse_toml(text), self._roots)

    def save(self, name: str, cfg: ModelConfig) -> None:
        text = dumps(cfg)
        tomllib.loads(text)  # the writer must always produce valid TOML
        self.write_text(name, text)

    def write_text(self, name: str, text: str) -> None:
        """Write the file as given; check it with parse() before."""
        path = self.path_of(name)
        fd, tmp_name = tempfile.mkstemp(dir=self.folder, prefix=f".{path.name}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            set_file_owner(tmp, self._owner)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)  # only left after a failure; os.replace moved it otherwise

    def rename(self, name: str, new_name: str) -> None:
        """Give the settings file another name. Never writes over other settings."""
        old, new = self.path_of(name), self.path_of(new_name)
        if not old.is_file():
            raise ConfigError(f"There are no settings for {name}.")
        if new.exists() or new.is_symlink():
            raise ConfigError(f"Settings named {new_name} already exist.")
        os.rename(old, new)

    def delete(self, name: str) -> None:
        path = self.path_of(name)
        try:
            path.unlink()
        except FileNotFoundError:
            raise ConfigError(f"There are no settings for {name}.") from None


def _valid_name(name: str) -> bool:
    try:
        check_model_name(name)
    except LaunchError:
        return False
    return True
