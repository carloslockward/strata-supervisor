"""Per-model settings in /config/models/<name>.toml and their `strata launch` flags.

These files are authoritative (IMPLEMENTATION.md, section 5, point 6): the launch always gets
`--save-preset <name>` and never `--preset`, so a setting deleted here does not live on in
Strata's own preset. The files are flat, read with tomllib and written by the small writer below,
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
from ..core.ownership import Owner, set_file_owner

KV_FORMATS = ("int8", "k8v4", "q4_0", "fp16")
# Families with KV formats of their own (Strata 0.2.21 and later). "" in the file means Strata's default (no --kv).
# Inkling-2-Mini: strata_cli/launch/settings.py inkling_kv_modes (fp16 and fp8 everywhere, k8v8 and k8v4 on CUDA; on HIP,
# Metal and SYCL Strata turns those two into fp8 and says so). Qwen3.6-35B-A3B: its engine takes fp32 (the default), fp16,
# fp8 and fp4, but `strata launch --kv` accepts only fp16 and fp8 of them (settings.py KV_MODES; runner.py passes those on
# for arch qwen35moe). Ornith-1.5-35B-A3B (Strata 0.2.23, #7134) is the same architecture on the same engine path,
# so the same two. Inkling-2-Mini's default since Strata 0.2.24 is "auto": fp8 on NVIDIA cards, fp16 elsewhere. Hy4-Flash: none. A Flash-Next value left in such a file (int8, the old default) also means Strata's
# default: it is accepted and not passed on. Qwen4-35B-A3B (Strata 0.2.26): int8 (its default), fp16, k8v4, q4_0, and fp8
# on CUDA only (strata_control/qwen4_family.py KV_CHOICES, KV_BACKENDS; runner.py passes --kv for it). Ling-3.2-Air
# (Strata 0.2.25): none (runner.py passes --kv only to the non-native families and Qwen4). NemoChonk-Nano-95B-A7B
# (Strata 0.2.35): bf16 (its default), q8_0, q4_0 (nemochonk_family.KV_FORMATS), for the community GGUF engine only,
# which Strata 0.2.36 no longer runs (GGUF_UNSUPPORTED_WORDS); Strata's own .strata builds plan their cache themselves
# and the launch drops --kv for them (runner.py apply_nemochonk_choices), so the form offers none. Muse-Glimmer 1.5 30B
# (Strata 0.2.38): glimmer_family.KV_FORMATS; its default "auto" follows the card and is always passed (to_flags).
OWN_KV_FORMATS = {
    "inkling-2-mini": ("fp16", "fp8", "k8v8", "k8v4"),
    "qwen36": ("fp16", "fp8"),
    "ornith": ("fp16", "fp8"),
    "hy4-flash": (),
    "qwen4-35b-a3b": ("int8", "fp16", "k8v4", "q4_0", "fp8"),
    "ling-3.2-air": (),
    "nemochonk": ("bf16", "q8_0", "q4_0"),
    "glimmer": ("auto", "fp16", "q8_0", "q5_0", "q4_1", "nvfp4", "q4_0"),
}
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
NATIVE_FAMILIES = frozenset({"hy4-flash", "inkling-2-mini", "ling-3.2-air", "qwen4-35b-a3b", "nemochonk", "glimmer"})
LING = "ling-3.2-air"
QWEN4 = "qwen4-35b-a3b"
NEMOCHONK = "nemochonk"
GLIMMER = "glimmer"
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
# one (Strata 0.2.35, nemochonk_family.PARALLEL_MAX); Muse-Glimmer 1.5 30B up to 64 (glimmer_family.PARALLEL_MAX), but
# only on one card: with two its engine refuses to start (_validate); the others up to 8.
MAX_PARALLEL = {"inkling-2-mini": 64, LING: 1, QWEN4: 8, NEMOCHONK: 1, GLIMMER: 64}

# Options of one family only (`strata launch` flags, strata_cli/launch/cmd.py, Strata 0.2.27). "" or 0 means Strata's
# choice: the flag is left out. Ling-3.2-Air: --thinking, --tier, --vram-budget-gib, --ram-budget-gib, --turbo-ssd,
# --expert-skip, --cpu-coexec. Qwen4-35B-A3B: --effort, --ple, --loop (--ple default|bf16 since 0.2.32 for the K-quant
# builds and GSQ-RCO-IQ3_S, qwen4_family.gguf_ple_options; q4|q8 for the .strata builds). NemoChonk-Nano-95B-A7B
# (Strata 0.2.35): --effort (off/low/high/xhigh; Strata turns xhigh into the model's "max", nemochonk_family.REASONING_ALIASES).
# Its --tier is left out: Strata's .strata builds plan the tiers themselves and the launch does not pass it to the engine.
# Muse-Glimmer 1.5 30B (Strata 0.2.38): --effort low|medium|high|xhigh; Strata reads "off" as low, so it is not offered.
# An option can belong to several families (effort). The drafter (--drafting) is offered to two families, so it has its
# own table below.
THINKING_MODES = ("", "on", "off")
TIER_MODES = ("", "A", "B", "C")
TURBO_SSD_MODES = ("", "on")
EXPERT_SKIP_MODES = ("", "off", "medium")
EFFORT_MODES = ("", "off", "low", "high", "xhigh")
GLIMMER_EFFORT_MODES = ("", "low", "medium", "high", "xhigh")
PLE_MODES = ("", "q4", "q8", "default", "bf16")
LOOP_MODES = ("", "on", "off")
FAMILY_OPTIONS = {
    LING: ("thinking", "tier", "ling_vram_budget_gib", "ling_ram_budget_gib", "turbo_ssd", "expert_skip", "cpu_coexec"),
    QWEN4: ("effort", "ple", "loop"),
    NEMOCHONK: ("effort",),
    GLIMMER: ("effort",),
}
FAMILY_TITLES = {LING: "Ling-3.2-Air", QWEN4: "Qwen4-35B-A3B", NEMOCHONK: "NemoChonk-Nano-95B-A7B",
                 GLIMMER: "Muse-Glimmer 1.5 30B"}
# `strata launch --drafting` (strata_cli/launch/settings.py DRAFTING_MODES), offered per family. "" = Strata's choice.
# Qwen4-35B-A3B (0.2.29): dflash2 instead of the MTP file, NVIDIA RTX 20 and newer (qwen4_family.dflash2_ready).
# Qwen3.8-Flash-Next Coder (0.2.32, drafting.NAMED_ONLY_FAMILIES): Auto starts DFlash2 on RTX 4090 and RTX 50
# (drafting.AUTO_DFLASH2_NAMED) and the draft layer elsewhere; mtp or dflash2 by name. "Off" is the draft layer field
# (mtp off), so the two are not set against each other.
CODER = "coder"
DRAFTING_MODES = {QWEN4: ("", "dflash2"), CODER: ("", "mtp", "dflash2")}
DEFAULT_MAX_PARALLEL = 8

MODEL_SIZE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}")
FAMILY = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}")
CONTEXT = re.compile(r"[0-9]{1,8}|[0-9]{1,5}[kKmM]")
SET_ENTRY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(=[^\s\x00-\x1f\x7f]*)?")
MAX_SET_ENTRIES = 32
MAX_NOTES = 2000

# Settings the form or the launcher set themselves. In the free --set list they would undo the single
# RAM-mode choice, or fight the host, port and parallel overrides Strata writes into the profile
# (runner.py, ensure_profile(), v0.2.9), which the API-port placeholder relies on.
MANAGED_SET_NAMES = frozenset({
    "resident-experts", "resident-budget-gib", "mmap-experts", "vram-reserve-mib", "vram-reserve-later-mib",
    "host", "port", "parallel", "gpu", "gpu-roles", "api-key", "vision", "mtp", "kv", "max-context",
})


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
    # Qwen4-35B-A3B, NemoChonk-Nano-95B-A7B and Muse-Glimmer 1.5 30B (effort only)
    effort: str = ""
    drafting: str = ""
    ple: str = ""
    loop: str = ""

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
                 "thinking", "tier", "turbo_ssd", "expert_skip", "effort", "drafting", "ple", "loop"):
        value = getattr(cfg, name)
        if not isinstance(value, str):
            raise ConfigError(f"{name} must be text.")
        setattr(cfg, name, value.strip() if name != "notes" else value)
    for name in ("parallel", "ram_budget_gib", "ling_vram_budget_gib", "ling_ram_budget_gib", "cpu_coexec"):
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
    own_kv = OWN_KV_FORMATS.get(cfg.family)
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
    if cfg.family in NATIVE_FAMILIES - READER_CHOICE_FAMILIES and cfg.vision not in ("off", "on"):
        raise ConfigError("vision must be 'off' or 'on' for this model: its engine has its own picture reader.")
    if cfg.ram_mode == "budget":
        if not 1 <= cfg.ram_budget_gib <= 4096:
            raise ConfigError("The RAM budget must be 1 to 4096 GiB.")
    for name in ("vram_reserve_mib", "vram_reserve_later_mib"):
        value = getattr(cfg, name)
        if value is not None and not 0 <= value <= 262144:
            raise ConfigError(f"{name} must be 0 to 262144 MiB.")
    cfg.gpu_roles = normalize_roles(cfg.gpu_roles)
    if cfg.family == GLIMMER and cfg.parallel > 1 and cards_in_use(cfg.gpu_roles) > 1:
        raise ConfigError("parallel must be 0 or 1 with two cards: this model's engine takes several requests at once on one card only.")
    if not isinstance(cfg.extra_set, list) or not all(isinstance(x, str) for x in cfg.extra_set):
        raise ConfigError("extra_set must be a list of KEY=VALUE texts.")
    cfg.extra_set = [x.strip() for x in cfg.extra_set if x.strip()]
    if len(cfg.extra_set) > MAX_SET_ENTRIES:
        raise ConfigError(f"At most {MAX_SET_ENTRIES} advanced settings.")
    for entry in cfg.extra_set:
        if not SET_ENTRY.fullmatch(entry):
            raise ConfigError(f"{entry!r} is not KEY=VALUE (no spaces, the key made of letters, digits, '_', '.', '-').")
        key = entry.split("=", 1)[0].lstrip("-").lower().replace("_", "-")
        if key in MANAGED_SET_NAMES or (cfg.family == GLIMMER and key == "gpus"):  # gpus: to_flags() sets it from the roles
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
            raise ConfigError("drafting is only for Qwen4-35B-A3B and the Qwen3.8-Flash-Next Coder; leave it empty for this model.")
        _one_of("drafting", cfg.drafting, DRAFTING_MODES[cfg.family])
        if cfg.family == CODER and cfg.mtp == "off":
            raise ConfigError("The draft layer is off, so there is no drafter to choose: leave the drafter empty or turn the draft layer on.")
    _one_of("ple", cfg.ple, PLE_MODES)
    _one_of("loop", cfg.loop, LOOP_MODES)
    for name in ("ling_vram_budget_gib", "ling_ram_budget_gib"):
        if not 0 <= getattr(cfg, name) <= 4096:
            raise ConfigError(f"{name} must be 0 (Strata's choice) or 1 to 4096 GiB.")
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


def cards_in_use(roles: str) -> int:
    """How many cards the roles switch on (main and helpers); 0 when Strata chooses the cards."""
    return sum(1 for part in roles.split(",") if part and not part.endswith("=off"))


def to_flags(cfg: ModelConfig) -> list[str]:
    """`strata launch` flags for this config. The fixed flags (port, access, preset) come from the launcher."""
    flags: list[str] = []
    if cfg.model:
        flags += ["--model", cfg.model]
    if cfg.family:
        flags += ["--family", cfg.family]
    if cfg.model_path:
        flags += ["--model-path", cfg.model_path]
    native = cfg.family in NATIVE_FAMILIES
    flags += ["--context", cfg.context]
    own_kv = OWN_KV_FORMATS.get(cfg.family)
    if own_kv is None:
        flags += ["--kv", cfg.kv]
    elif cfg.kv in own_kv:
        flags += ["--kv", cfg.kv]  # else Strata's default for this family
    elif cfg.family == GLIMMER:
        # setup writes the format into the build's run config and a launch without --kv keeps the last one, so
        # Strata's default is said by its name
        flags += ["--kv", "auto"]
    flags += ["--vision", cfg.vision]  # always explicit, the defaults disagree (IMPLEMENTATION.md, 5.11)
    if cfg.family in MTP_FLAG_FAMILIES:
        if cfg.mtp:
            flags += ["--mtp", cfg.mtp]  # the MTP sidecar file, NemoChonk's DMTP5 file; else Strata's default
    elif native and cfg.mtp == "off":
        flags += ["--drafting", "off"]  # the drafter (DFly2, DFlash 2); else Strata's default (inkling_kind.wants_drafter)
    elif cfg.mtp and not native:
        flags += ["--mtp", cfg.mtp]
    if cfg.parallel:
        flags += ["--parallel", str(cfg.parallel)]
    elif cfg.family == GLIMMER:
        flags += ["--parallel", "1"]  # Strata's default (DEFAULT_PARALLEL); without the flag the last number stays, as with --kv
    if cfg.gpu_roles:
        flags += ["--gpu-roles", cfg.gpu_roles]  # roles only, never --gpu (IMPLEMENTATION.md, 5.2)
    if not native:  # these engines have no RAM mode and no VRAM reserve
        if cfg.ram_mode == "resident-experts":
            flags += ["--set", "resident-experts="]
        elif cfg.ram_mode == "budget":
            flags += ["--set", f"resident-budget-gib={cfg.ram_budget_gib}"]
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
    elif cfg.family == GLIMMER and cfg.gpu_roles:
        # Works around a Strata bug (0.2.38, read in its source): only setup writes the engine's --gpus, from the cards
        # of the install; a launch with other cards leaves it (runner.py apply_cards). One card then fails with "Requested
        # --gpus 2", two run on the helper alone. The engine takes two at most (IMPLEMENTATION.md, section 6).
        flags += ["--set", f"gpus={min(cards_in_use(cfg.gpu_roles), 2)}"]
    flags += _family_flags(cfg)
    for entry in cfg.extra_set:
        flags += ["--set", entry]
    return flags


def _family_flags(cfg: ModelConfig) -> list[str]:
    """Ling-3.2-Air's, Qwen4-35B-A3B's, NemoChonk-Nano-95B-A7B's and Muse-Glimmer 1.5 30B's own `strata launch` flags, and the drafter
    (DRAFTING_MODES); nothing for an empty option."""
    flags: list[str] = []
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
    return flags


# ---- files


def dumps(cfg: ModelConfig) -> str:
    """Flat TOML: strings, integers and one list of strings. Unset optional values are left out, and so are the
    options of one family (FAMILY_OPTIONS) while they are empty, so other configs' files do not grow."""
    family_only = {n for names in FAMILY_OPTIONS.values() for n in names} | {"drafting"}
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
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ConfigError(f"There are no settings for {name}.") from None
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(f"{path.name} cannot be read: {exc}") from None
        try:
            return from_dict(data, self._roots)
        except ConfigError as exc:
            raise ConfigError(f"{path.name}: {exc}") from None

    def save(self, name: str, cfg: ModelConfig) -> None:
        path = self.path_of(name)
        text = dumps(cfg)
        tomllib.loads(text)  # the writer must always produce valid TOML
        fd, tmp_name = tempfile.mkstemp(dir=self.folder, prefix=f".{path.name}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            set_file_owner(tmp, self._owner)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)  # only left after a failure; os.replace moved it otherwise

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
