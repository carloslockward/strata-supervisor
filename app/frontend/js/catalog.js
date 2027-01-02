// Strata's models as the UI knows them: the engine kinds and what each one allows, the family options, the plain
// names and groups of the desktop app, and lookups in Strata's catalog (GET /api/models). No DOM here.
import { state } from "./state.js";

// Where Strata keeps the models it downloads itself (docs/USER-GUIDE.md, section 4).
export const STRATA_MODELS_DIR = "/data/Strata-data/models";
export const NAME_PATTERN = /^[a-z][a-z0-9_]*(-[a-z0-9_]+)*$/;

export const RAM_MODES = [
  { id: "normal", title: "Normal", slow: false,
    text: "All experts stay in RAM, including those on the cards. Uses the most RAM. No reads from the SSD." },
  { id: "resident-experts", title: "Only what no card holds", slow: false,
    text: "Experts kept on a graphics card are left out of RAM. Uses much less RAM. No reads from the SSD." },
  { id: "budget", title: "RAM budget", slow: true,
    text: "Keeps up to N GiB of experts in RAM and reads the rest from the SSD when needed." },
  { id: "mmap-experts", title: "From the model files", slow: true,
    text: "Reads experts straight from the model files. The system frees this RAM when other programs need it. Uses the least fixed RAM." },
];

export const DEFAULTS = { model: "", family: "", model_path: "", context: "32k", kv: "int8", vision: "off", mtp: "", parallel: 0,
  gpu_roles: "", ram_mode: "normal", ram_budget_gib: 0, vram_reserve_mib: null, vram_reserve_later_mib: null, extra_set: [], notes: "",
  thinking: "", tier: "", ling_vram_budget_gib: 0, ling_ram_budget_gib: 0, turbo_ssd: "", expert_skip: "", cpu_coexec: 0,
  effort: "", drafting: "", ple: "", loop: "", hy4_resident_experts: "", hy4_expert_vram_gib: 0, hy4_draft_tokens: 0,
  kv_resident: "", kv_grow: "", vision_tokens: 0, tp: "", nemochonk_ram_budget_gib: 0 };

export const PLE_HINT = "the n-gram table the model reads beside its weights; Strata takes q8 when the RAM holds it";
export const PLE_BF16_HINT = "the n-gram table the model reads beside its weights. BF16 is slightly closer to the original model on "
  + "the larger builds; Strata keeps the last choice for later starts, and reads the table from the disk when the RAM does not hold it";

// The drafter by name (`strata launch --drafting`, model_config.DRAFTING_MODES), per family; "" = Strata's choice.
// "Off" stays in the draft layer field. Qwen4-35B-A3B (0.2.29): DFlash2 where Strata offers it (probe field dflash2;
// 0.2.33: NVIDIA, AMD by card class, Intel), with Strata's own line why not or that it was slower (dflash2_note/_hint).
// The Qwen3.8-Flash-Next Coder (0.2.32): Strata's Auto starts DFlash2 on RTX 4090 and RTX 50, the draft layer elsewhere.
export const DRAFTING = {
  "qwen4-35b-a3b": { choices: [["", "Strata's choice (MTP file)"], ["dflash2", "DFlash2 (fetches 0.8 GB once)"]] },
  coder: { choices: [["", "Strata's choice (DFlash2 on RTX 4090 and RTX 50, else the draft layer)"], ["mtp", "the draft layer (MTP)"],
    ["dflash2", "DFlash2 (fetches its drafter once)"]],
    hint: "DFlash2 drafts with a separate small model; Strata measured it faster for the Coder on RTX 4090 and RTX 50 cards only" },
  // Hy4.1-Flash (0.2.43, strata_control/hy4_flash.py); not for Hy4.0's builds
  "hy4-flash": { choices: [["", "Strata's choice (DFly2.1)"], ["mtp", "the model's own draft layer (MTP)"]],
    hint: "DFly2.1 is a small extra file (0.9 GB) that Strata downloads with the model; the draft layer is part of the model and "
      + "takes about 4 GB of VRAM" },
};
export const draftingOf = (row) => (row && (row.family !== "hy4-flash" || row.hy41) && DRAFTING[row.family]) || null;

export const DFLASH2_HINT = "DFlash2 drafts with a separate small model: faster for code, JSON and tool calls, chat can be a "
  + "little slower";

export const EFFORT_HINT = "how hard it thinks before it answers; off answers at once. A request can still ask for another level.";

// Options of one family only (model_config.FAMILY_OPTIONS, `strata launch` flags of Strata 0.2.27). "" or 0 = Strata's
// choice. "basic" ones sit in section 2, the others in the collapsed Advanced card (the rule for every family). Two
// families may have an option of the same name (effort: Qwen4, NemoChonk, Muse-Glimmer); each gets its own field (fields.js).
//
// Three options of Strata 0.2.45 that several engines take (model_config.py KV_RESIDENT_MODES, KV_GROW_MODES, takes_vision_tokens).
const KV_RESIDENT = { name: "kv_resident", label: "Context cache on the card",
  choices: [["", "Strata's choice"], ["off", "all of it"], ["16k", "16K tokens, the rest in RAM"], ["32k", "32K tokens, the rest in RAM"],
    ["48k", "48K tokens, the rest in RAM"], ["64k", "64K tokens, the rest in RAM"], ["128k", "128K tokens, the rest in RAM"]],
  hint: "for long contexts on a small card: leaves more VRAM for the experts, but takes RAM and can be slower" };
const KV_GROW = { name: "kv_grow", label: "Growing context cache",
  choices: [["", "Strata's choice"], ["on", "on"], ["off", "off: all of it reserved at the start"]],
  hint: "on: the cache takes VRAM only as the context fills, the experts use the rest until then" };
const VISION_TOKENS = { name: "vision_tokens", label: "Tokens per picture", number: [0, 16384], unit: "tokens",
  hint: "the most tokens one picture becomes, e.g. 1024 for small print; more is more exact and slower · 0 = Strata's choice" };

// Strata 0.2.49 `--tp`, NVIDIA only (form.js hides it elsewhere). Needs two cards, one request at a time (model_config.py).
const tensorParallel = (auto, hint) => ({ name: "tp", label: "Tensor parallelism", cudaOnly: true,
  choices: [["", `Strata's choice (${auto})`], ["on", "on"], ["off", "off"]],
  hint: `two NVIDIA cards work on every layer together, made for two equal cards · one request at a time${hint}` });

export const ENGRAM_HINT = "a table every GSQ-RCO build shares, downloaded once · IQ4_NL: 91 GB less to download and to read from the "
  + "SSD, a little less exact";

export const FAMILY_OPTIONS = {
  flash: [VISION_TOKENS],
  own: [VISION_TOKENS],
  ling32: [
    { name: "thinking", label: "Thinking", basic: true, choices: [["", "Strata's choice (off)"], ["on", "on"], ["off", "off"]],
      hint: "on: it thinks before it answers (shown as reasoning). A request can still ask the other way." },
    { name: "tier", label: "Memory tier",
      choices: [["", "Strata's choice (auto)"], ["A", "A: all in VRAM"], ["B", "B: VRAM + RAM"], ["C", "C: VRAM + RAM + SSD (slow)"]],
      hint: "where the experts live; auto lets Strata choose from VRAM, RAM and disk" },
    { name: "ling_vram_budget_gib", label: "VRAM budget", number: [0, 4096], unit: "GiB",
      hint: "the most of the card the engine may use · 0 = what is free" },
    { name: "ling_ram_budget_gib", label: "RAM budget", number: [0, 4096], unit: "GiB",
      hint: "the most RAM the engine may hold · 0 = the available RAM less 6 GiB" },
    { name: "turbo_ssd", label: "Turbo SSD", choices: [["", "off"], ["on", "on (faster, may change answers)"]],
      hint: "tier C only: skips a cold expert from the SSD once enough of the routing weight is covered" },
    { name: "expert_skip", label: "Expert skip",
      choices: [["", "Strata's choice (as installed)"], ["off", "off"], ["medium", "medium (faster, slightly less exact)"]],
      hint: "leaves out experts that carry little of a token's weight; about 1 word in 60 differs" },
    { name: "cpu_coexec", label: "CPU threads for experts", number: [0, 64], unit: "threads",
      hint: "CPU threads work on the experts not on the card · 0 = off; answers stay the same" },
  ],
  qwen4: [
    { name: "effort", label: "Thinking effort", basic: true,
      choices: [["", "Strata's choice (high)"], ["off", "off"], ["low", "low"], ["high", "high"], ["xhigh", "xhigh"]],
      hint: "how hard it thinks before it answers; off answers at once. A request can still ask for another level." },
    // q4/q8 for the .strata builds, default/bf16 for the GGUF builds that offer it (Strata 0.2.32); the form shows
    // only those of the chosen build (probe field ple_choices, settings/form.js).
    { name: "ple", label: "PLE table", choices: [["", "Strata's choice"], ["q4", "q4 (11.5 GB)"], ["q8", "q8 (21.8 GB, more exact)"],
      ["default", "the build's own table (Q8_0, 21.8 GB)"], ["bf16", "full precision, BF16 (41 GB, about 19 GB more)"]],
      hint: PLE_HINT },
    { name: "loop", label: "Loop (2 steps)", choices: [["", "Strata's choice (off)"], ["on", "on (slower, fetches 0.15 GB)"], ["off", "off"]],
      hint: "the model goes over its reasoning a second time; one request at a time" },
    KV_RESIDENT, KV_GROW, VISION_TOKENS,
    tensorParallel("on with two equal cards", " · on lets you switch on a second card in section 3; not together with Loop"),
  ],
  // NemoChonk-Nano-95B-A7B (Strata 0.2.35): the model card's levels low, high and max (Strata takes xhigh for max,
  // nemochonk_family.REASONING_ALIASES); off answers without the reasoning block.
  nemochonk: [
    { name: "effort", label: "Thinking effort", basic: true,
      choices: [["", "Strata's choice (high)"], ["off", "off"], ["low", "low"], ["high", "high"], ["xhigh", "max"]],
      hint: "how hard it thinks before it answers; off answers at once. A request can still ask for another level." },
    KV_RESIDENT, KV_GROW,
    { name: "nemochonk_ram_budget_gib", label: "RAM limit for experts", number: [0, 4096], unit: "GiB",
      hint: "the most RAM the experts may take; Strata can take less, what fits nowhere is read from the SSD · 0 = Strata's choice, by the free RAM" },
    tensorParallel("the second card holds experts", " · only with pictures off; else, and with unequal cards, the second card holds experts as before"),
  ],
  // Muse-Glimmer 1.5 30B (Strata 0.2.38, glimmer_family.REASONING_LEVELS); it always thinks: Strata reads "off" as low.
  glimmer: [
    { name: "effort", label: "Thinking effort", basic: true,
      choices: [["", "Strata's choice (xhigh)"], ["low", "low"], ["medium", "medium"], ["high", "high"], ["xhigh", "xhigh"]],
      hint: "how hard it thinks before it answers; it cannot be switched off. A request can still ask for another level." },
    tensorParallel("on with two equal RTX 50 cards", ""),
  ],
  // Hy4.1-Flash (Strata 0.2.43): `strata launch` --resident-experts, --expert-vram and --draft-tokens; since 0.2.45 also
  // --effort (the form shows only the levels of the chosen build, probe field effort_levels) and --kv-resident.
  hy41: [
    { name: "effort", label: "Thinking effort", basic: true,
      choices: [["", "Strata's choice (high)"], ["off", "off"], ["low", "low"], ["high", "high"], ["xhigh", "max"]],
      hint: EFFORT_HINT },
    KV_RESIDENT,
    { name: "hy4_resident_experts", label: "Experts in RAM",
      choices: [["", "Strata's choice (all)"], ["on", "only what the card does not hold"], ["off", "all"]],
      hint: "all: a copy of every expert is kept in RAM, also of those on the card · only what the card does not hold: uses less RAM" },
    { name: "hy4_expert_vram_gib", label: "Experts on the card", number: [0, 4096], unit: "GiB",
      hint: "VRAM for the experts · 0 = Strata's choice: what the card has left" },
    { name: "hy4_draft_tokens", label: "Drafted tokens", number: [0, 7], unit: "tokens",
      hint: "how many tokens the drafter guesses per step · 0 = Strata's choice" },
    // Strata 0.2.47, the GSQ-RCO builds only (probe field option_files, settings/form.js syncEngram)
    { name: "hy4_engram", label: "Engram table", basic: true,
      choices: [["", "Strata's choice (BF16, 126.7 GB)"], ["bf16", "BF16 (126.7 GB, full precision)"], ["iq4_nl", "IQ4_NL (35.6 GB)"]],
      hint: ENGRAM_HINT },
  ],
};
export const ALL_FAMILY_OPTIONS = Object.values(FAMILY_OPTIONS).flat();

// ---- engine kinds
//
// Every catalog row runs on one of these, and each says what the form offers for it (settings/), what the overview
// shows (pages/config.js) and how many cards and requests it takes. A new family of Strata gets one entry here.
//
//   flash    Qwen3.8-Flash-Next and its editions: Strata's main engine, everything in the form applies.
//   own      Qwen3.6-35B-A3B and Ornith (catalog own_path, Strata 0.2.16 and later): an engine path of its own on the
//            main card; since Strata 0.2.45 a second NVIDIA card can hold more experts (--peer-device, runner.py
//            apply_cards(); up to 0.2.44 the helper took the main card's place).
//   hy41     Hy4.1-Flash, the GGUF builds of Strata 0.2.43 and 0.2.45 (catalog native "hy4" with hy41 set).
//   hy4, inkling, ling32, qwen4, nemochonk, glimmer, dsv41: families with an engine program and model files of their own (catalog
//            native, Strata 0.2.18 and later). No RAM modes or VRAM reserve; pictures only on or off.
//
// Hy4-Flash's drafter is built into the .strata file (DFly2) and on by default. That is Hy4.0, no longer
// offered since Strata 0.2.43. Hy4.1-Flash runs on one card, since Strata 0.2.45 also on two NVIDIA or two AMD cards
// (hy4_flash.py defaults()), with DFly2.1 as an extra file.
// Inkling-2-Mini's is DFlash 2 (Strata
// 0.2.23), a file Strata downloads beside every build (dflash2.safetensors); without it the model starts without a
// drafter (inkling_kind.drafter_args). Strata measures at the first start of a setup whether it is faster on this card
// and keeps it only then (inkling_kind.wants_drafter, "auto"), and leaves it off on a CUDA layer split (#6741).
// Ling-3.2-Air (Strata 0.2.25) and Qwen4-35B-A3B (0.2.26): one card (their planners look at the biggest card only,
// ling32_fit / qwen4_fit), the drafter an MTP sidecar file (`--mtp`, Strata's default auto: the engine decides at the start).
// Several cards (setup.py, install_hy4_flash and install_inkling2, v0.2.20): Hy4-Flash up to 4 on every backend,
// Inkling-2-Mini up to 4 on CUDA and 2 elsewhere. Strata keeps the first ones of helpers + main (main last), so more cards
// than that would cut the main card.
// NemoChonk-Nano-95B-A7B (Strata 0.2.35): two cards at most (nemochonk_fit.MAX_GPUS; with more it keeps the two with the
// most VRAM). Since 0.2.36 the second card is used only on NVIDIA and only when every expert fits in the two cards'
// VRAM (--peer-device has no pool, #10329, #10433); otherwise Strata runs on the strongest card with the rest in RAM
// (nemochonk_fit.launch_plan) and says so. Up to 0.2.48 the engine got the wrong
// number for the second card (3090 + 5060 Ti); right since 0.2.49. Up to 4 requests
// at once on one NVIDIA card since 0.2.48 (probe field parallel_max), without the drafter. Its drafter is
// the DMTP5 file (1.1 GB), on by default on the cards that draft with it since 0.2.36 (dmtp5_default). Strata's
// builds plan the memory tiers themselves, so no tier; the KV format since 0.2.47. On two AMD cards since 0.2.47 --peer-pool.
//
// Muse-Glimmer 1.5 30B (Strata 0.2.38): a dense model in .gguf files on strata-glimmer. Split over the cards by
// their memory: up to 8 on NVIDIA since 0.2.49, with several requests at once; two on AMD, one request at a time. The supervisor tells the engine the number of cards
// itself (model_config.to_flags), and a new config starts on the main card only (startOneCard).
//
// DeepSeek-V4.1-Flash-1214 (Strata 0.2.39): .gguf files on strata-dsv41, split over every card that is on. Strata's launch
// passes no thinking effort to it, and its setup plans the memory for one request, so the form offers neither (model_config.py).
//
// KV formats (model_config.KV_FORMATS, OWN_KV_FORMATS): [value, label], "" = Strata's default (no --kv); null = none.

export const FLASH_KV = [["int8", "int8 (default)"], ["k8v4", "k8v4 (23 % less than int8)"], ["q4_0", "q4_0 (about half of int8)"],
  ["fp16", "fp16 (twice int8)"]];

const isCuda = (b) => b === "cuda";
const DEFAULT_PARALLEL_HINT = (top) => `0 = fit to the cards · up to ${top}`;
const NO_KV_HINT = "not used: this model's engine keeps its own cache format";

const NEMOCHONK_RAM_TEXT = "This model runs on its own engine program with its own model files. It places the experts "
  + "itself: the most-used ones on the card, the rest in RAM, and only what fits in neither is read from the SSD. There "
  + "are no RAM modes. \"GPU memory for other apps\" keeps that much free on each card it uses; empty lets it fill the "
  + "card. The memory figures on the model page are Strata's own.";
const GLIMMER_RAM_TEXT = "This model runs on its own engine program and is not made of experts: all of it belongs on the "
  + "card. What does not fit there is kept in RAM and computed by the CPU, which is slower. There are no RAM modes. "
  + "The memory figures on the model page are Strata's own.";
const GLIMMER_CARD_TEXT = (backend) => "One card is enough for most versions. A second card as helper splits the model over both by "
  + "their memory, for the bigger versions. They are slower when the model fits on one. "
  + (isCuda(backend) ? "Up to 8 NVIDIA cards." : "Two cards at most, and they answer one request at a time.");
const DSV41_CARD_TEXT = "The model is split over all cards that are on. Several cards are not tested yet; Strata's memory "
  + "figures count every card as big as the biggest one.";
const NEMOCHONK_CARD_TEXT = (backend) => (backend === "hip"
  ? "One card is enough. Since Strata 0.2.47 a second AMD card as helper holds more of the experts, which can help when they do "
    + "not fit on the main card. We have not tested two AMD cards; the memory figures on this page are for one card."
  : "The main card runs this model. A second NVIDIA card as helper holds part of the experts: when both together hold all of "
    + "them, the model needs much less RAM. Two cards at most. The memory figures on this page are for one card.");

// Qwen3.6's engine path has no RAM modes: the engine places the experts itself.
const OWN_RAM_TEXT = "This model runs on Strata's own engine path: it keeps every expert it can on the main card, and when not "
  + "all fit, a copy of every expert in RAM. There are no RAM modes and no VRAM reserve. To leave VRAM free for other "
  + "programs, set expert-vram=GiB (the experts' share of the card) under Advanced.";
const NATIVE_RAM_TEXT = "This model runs on its own engine program with its own model files. It places the experts itself: "
  + "on the card, in RAM, and what does not fit is read from the SSD. There are no RAM modes and no VRAM reserve. "
  + "The memory figures on the model page are Strata's own.";
const OWN_CARD_TEXT = (backend) => (isCuda(backend)
  ? "The main card runs this model. A second card as helper holds more of the experts. That can be faster when only a "
    + "small part of them fits on the main card. Try both: with an RTX 3090 and a slower "
    + "RTX 5060 Ti, the RTX 3090 alone was faster."
  : "This model runs on one card only, the main one. The other cards stay off.");
const SIDECAR_CARD_TEXT = "This model runs on one card only, the main one: Strata plans it for one card and keeps whatever "
  + "does not fit there in RAM (or on the SSD). The other cards stay off.";

const HY41_CARD_TEXT = (backend) => (hy41Cards(backend) > 1
  ? "The main card runs this model. A second card of the same make as helper holds more of the experts and can make it much "
    + "faster. What fits on neither is kept in RAM or read from the SSD."
  : "This model runs on one card only, the main one. What does not fit there is kept in RAM or read from the SSD.");
const hy41Cards = (backend) => (backend === "cuda" || backend === "hip" ? 2 : 1);

// Qwen4: `strata launch` without roles splits it over two NVIDIA cards (--layer-split auto, seen since 0.2.42), without the MTP drafter
const QWEN4_CARD_TEXT = "With a role per card this model runs on one card, the main one, and keeps whatever does not fit there in RAM. "
  + "The other cards stay off. With \"Strata's choice\" Strata may use several cards; in our test (RTX 3090 and RTX 5060 Ti) that was "
  + "slower than the RTX 3090 alone.";

const DRAFT_LAYER = { label: "Draft layer (MTP)", overviewLabel: "Draft layer", auto: "Strata's choice",
  off: "off (saves about 1 GB VRAM, slower)", canTurnOn: true, hint: "" };
const MTP_FILE = { label: "MTP file", overviewLabel: "MTP file", auto: "Strata's choice (auto)", off: "off", canTurnOn: true,
  hint: "a small file in the download that drafts several words per step; the answer stays the same · auto: the engine "
    + "loads it only where it pays" };

const FLASH = {
  id: "flash", own: false, native: false, sidecar: false, oneCard: false,
  kv: () => FLASH_KV, kvHint: () => "",
  drafter: DRAFT_LAYER,
  parallelMax: 8, parallelHint: DEFAULT_PARALLEL_HINT,
  cardLimit: () => Infinity, cardsNote: "", ramNote: "", pictureHint: () => "",
};

/** A text or a rule of an engine that may depend on the backend (oneCard, cardsNote). */
export const byBackend = (value, backend) => (typeof value === "function" ? value(backend) : value);

const OWN = {
  ...FLASH, id: "own", own: true, startOneCard: true,
  oneCard: (backend) => !isCuda(backend), cardLimit: (backend) => (isCuda(backend) ? 2 : 1),
  // Qwen3.6 and Ornith: fp32 by default; `strata launch --kv` takes fp16 and fp8 of its widths.
  kv: () => [["", "fp32 (Strata's default)"], ["fp16", "fp16 (half of fp32)"], ["fp8", "fp8 (a quarter of fp32)"]],
  kvHint: () => "the context cache on the card: fp16 halves it, fp8 quarters it",
  cardsNote: OWN_CARD_TEXT, ramNote: OWN_RAM_TEXT,
};

const NATIVE = {
  ...FLASH, own: true, native: true,
  kv: () => null, kvHint: () => NO_KV_HINT,
  drafter: { label: "Drafter", overviewLabel: "Drafter", auto: "Strata's choice", off: "off", canTurnOn: false, hint: "" },
  ramNote: NATIVE_RAM_TEXT,
  pictureHint: () => "on downloads the picture reader file with the model",
};

export const ENGINES = {
  flash: FLASH,
  own: OWN,
  hy4: {
    ...NATIVE, id: "hy4", parallelMax: 1, cardLimit: () => 4,
    drafter: { ...NATIVE.drafter, auto: "on (built into the model file)", overviewAuto: "on (built into the model file)",
      hint: "DFly2, built into the model file" },
  },
  inkling: {
    ...NATIVE, id: "inkling", parallelMax: 64, cardLimit: (backend) => (isCuda(backend) ? 4 : 2),
    // fp16 and fp8, on CUDA also k8v8 and k8v4 (elsewhere Strata turns those into fp8); its default since Strata 0.2.24
    // is fp8 on NVIDIA, fp16 elsewhere.
    kv: (backend) => [["", "Strata's default (fp8 on NVIDIA, else fp16)"], ["fp16", "fp16"], ["fp8", "fp8 (half of fp16)"],
      ...(isCuda(backend) ? [["k8v8", "k8v8"], ["k8v4", "k8v4"]] : [])],
    kvHint: (backend) => (isCuda(backend) ? "the engine's context cache" : "fp16 or fp8 on this backend; k8v8 and k8v4 need CUDA"),
    // Inkling: plain "Strata's choice" in the form (the longer text does not fit the field); the note below says it is measured.
    drafter: { ...NATIVE.drafter, overviewAuto: "Strata's choice (measured at the first start)",
      hint: "DFlash 2, a file Strata downloads with the model (dflash2.safetensors; without it the model runs without a "
        + "drafter) · on only when it is faster on this card (measured once, the first start takes a few minutes longer); "
        + "off when the layers are split over several NVIDIA cards" },
  },
  ling32: {
    ...NATIVE, id: "ling32", sidecar: true, oneCard: true, parallelMax: 1, cardLimit: () => 1, cardsNote: SIDECAR_CARD_TEXT,
    drafter: MTP_FILE,
    // `--vision gpu|cpu` (0.2.38): the engine's --vision-device; on: the card from 24 GiB as the card reports it
    // (vision_default_backend). A launch with on keeps the last place, and the size limit setup wrote for the CPU.
    readerChoice: true,
    pictureHint: () => "on downloads the picture reader file with the model (0.9 GB) and lets Strata place it: on a card that "
      + "reports 24 GB or more on the card, else on the CPU · on the card: it takes VRAM only while it reads a picture · on the CPU: "
      + "about 1 GB of RAM, big pictures are scaled down to about 1 megapixel · Strata keeps the last place for a downloaded model",
  },
  qwen4: {
    ...NATIVE, id: "qwen4", sidecar: true, oneCard: true, parallelMax: 64, cardLimit: () => 1, cardsNote: QWEN4_CARD_TEXT,
    drafter: MTP_FILE,
    // qwen4_family.KV_CHOICES, KV_BACKENDS: int8 by default, fp8 on CUDA only.
    kv: (backend) => [["", "Strata's default (int8)"], ["int8", "int8"], ["fp16", "fp16 (twice int8)"], ["k8v4", "k8v4 (less than int8)"],
      ["q4_0", "q4_0 (about half of int8)"], ...(isCuda(backend) ? [["fp8", "fp8"]] : [])],
    kvHint: (backend) => "the context cache of its 10 attention layers" + (isCuda(backend) ? "" : "; fp8 needs CUDA"),
    // Up to 64 (qwen4_family.PARALLEL_MAX); the row's parallel_max says what the installed engine takes for that build.
    parallelHint: (top) => `0 = Strata's choice (fit to the card on NVIDIA, 1 on AMD) · up to ${top}; one at a time with Loop on`,
    // Strata 0.2.28: its .strata builds read pictures only with engine 0.1.75 and newer (reads_pictures).
    pictureHint: (row) => (row && row.reads_pictures === false
      ? "this build reads no pictures with the installed engine: Strata switches them off"
      : NATIVE.pictureHint()),
  },
  nemochonk: {
    // "GPU memory for other apps" (Strata 0.2.35, serve/nemochonk_kind.py memory_args): the VRAM reserve, kept free on
    // each card it uses; without it the engine fills the card (only 0.375 GiB margin).
    ...NATIVE, id: "nemochonk", parallelMax: 4, cardLimit: () => 2, cardsNote: NEMOCHONK_CARD_TEXT, reserveEach: () => true,
    // Strata 0.2.48 (settings.py check_parallel(), docs/NEMOCHONK.md): text only, pictures run alone
    splitOneRequest: () => true,
    parallelHint: (top) => `0 = one at a time (Strata's default) · up to ${top} on one card; the drafter is then off, a picture waits `
      + "until the others are done, and each request needs room for its own context",
    // runner.py apply_nemochonk_choices() (Strata 0.2.47; before, it dropped --kv for these builds)
    kv: () => [["", "Strata's choice (bf16, smaller when memory is tight)"], ["bf16", "bf16 (always)"], ["q8_0", "q8_0 (about 60 % of bf16)"], ["fp8", "fp8 (60 % of bf16; RTX 50 only, else q8_0)"],
      ["q4_0", "q4_0 (about 40 % of bf16)"]],
    kvHint: () => "the context cache: a smaller format leaves more VRAM for the experts at long contexts",
    ramNote: NEMOCHONK_RAM_TEXT,
    // Strata 0.2.36: the drafter is on by default on the cards that draft with it (probe fields dmtp5_default and
    // dmtp5_possible, nemochonk_fit.default_drafting / drafts_here); a build installed by 0.2.35 has no DMTP5 file
    // and starts without it until `--mtp on` (nemochonk_family.DRAFT_NOT_DOWNLOADED_WORDS).
    drafter: { label: "Drafter (DMTP5)", overviewLabel: "Drafter", off: "off", canTurnOn: true,
      auto: (row) => nemochonkDrafterAuto(row),
      hint: (row) => "a small file that drafts several words per step; the answer stays the same · fetched once (1.1 GB) "
        + "when it is on"
        + (row && row.dmtp5_possible === false ? " · this card does not draft with it: Strata ignores on" : "")
        + " · off while the model takes several requests at once · a model downloaded without this file starts without it until you choose on" },
    // The picture reader's place (`--vision gpu|cpu`, model_config.READER_CHOICE_FAMILIES): on lets Strata choose.
    readerChoice: true,
    pictureHint: () => "on downloads the picture reader file with the model (1.7 GB); with on, Strata reads pictures on "
      + "the card · on the card: fast; it takes VRAM only while it reads a picture, some experts move to RAM for that moment · "
      + "on the CPU: slower, about 2 GB more RAM",
  },
};

ENGINES.glimmer = {
  ...NATIVE, id: "glimmer", parallelMax: 64, cardLimit: (backend) => (isCuda(backend) ? 8 : 2), cardsNote: GLIMMER_CARD_TEXT, ramNote: GLIMMER_RAM_TEXT,
  startOneCard: true, splitOneRequest: (backend) => !isCuda(backend),
  // the VRAM reserve: Strata 0.2.49; the AMD engine takes the number and does nothing with it
  reserveEach: (backend) => isCuda(backend),
  parallelHint: (top) => `0 = one at a time (Strata's default) · up to ${top}; each one needs room for its own context`,
  // glimmer_family.KV_FORMATS; auto (glimmer_fit.plan): by the card's memory and the context
  kv: () => [["", "Strata's choice (auto, by the card)"], ["fp16", "fp16"], ["q8_0", "q8_0 (about half of fp16)"], ["q5_0", "q5_0"],
    ["q4_1", "q4_1"], ["nvfp4", "nvfp4"], ["q4_0", "q4_0 (the smallest)"]],
  kvHint: () => "the context cache on the card: a smaller format leaves room for a longer context",
  drafter: { label: "Drafter (DFlash-2)", overviewLabel: "Drafter", off: "off", canTurnOn: true,
    auto: (row) => glimmerDrafterAuto(row),
    hint: "a small model that drafts several words per step; the answer stays the same · fetched once (1.6 GB) when it is "
      + "on · Strata keeps the last choice for a downloaded model: after off, choose on to get it back" },
  readerChoice: true,
  // on the card on every card since Strata 0.2.49 (glimmer_family.VISION_GPU_MIN_GIB 0; before: from 24 GB)
  pictureHint: () => "on downloads the picture reader file with the model (2.1 GB) and reads pictures on the card · "
    + "on the card: fast; where VRAM is free it keeps about 4 GB of it after the first picture, else it takes VRAM only while it reads one · on the CPU: slower, about 2 GB of "
    + "RAM · Strata keeps the last place for a downloaded model",
};

ENGINES.dsv41 = {
  ...NATIVE, id: "dsv41", parallelMax: 1, cardsNote: DSV41_CARD_TEXT,
  drafter: { ...NATIVE.drafter, label: "Drafter (DSpark-3)", auto: "Strata's choice (on)", overviewAuto: "Strata's choice (on)",
    hint: "a small model that drafts several words per step; the answer stays the same · its file (8.5 GB) is downloaded "
      + "with the model, also with off" },
  // dsv41_family.vision_device: the card from 23.5 GiB, else the CPU; `strata launch` has no working gpu|cpu for it
  pictureHint: () => "on downloads the picture reader file with the model (0.5 GB); Strata places it: on a card of 24 GB "
    + "and more on the card, else on the CPU",
};

// Hy4.1-Flash (Strata 0.2.43, strata_control/hy4_gguf.py and hy4_flash.py): KV_CHOICES, MAX_PARALLEL, default_vision_mode().
ENGINES.hy41 = {
  ...NATIVE, id: "hy41", oneCard: (backend) => hy41Cards(backend) === 1, parallelMax: 16, cardLimit: hy41Cards, startOneCard: true,
  cardsNote: HY41_CARD_TEXT,
  parallelHint: (top) => `0 = one at a time (Strata's default, the fastest for one user) · up to ${top}`,
  // hy4_flash.kv_format(): without --kv int8 where the engine has it, else fp16 (the AMD engine 0.1.95 refuses int8)
  kv: () => [["", "Strata's choice (int8, or fp16 where the engine has no int8)"], ["int8", "int8"], ["fp16", "fp16 (about 1.7 times int8)"]],
  kvHint: () => "the context cache on the card: about 1 GiB with int8 at 128K, 1.7 GiB with fp16 · not every engine has int8",
  drafter: { ...NATIVE.drafter, label: "Drafting", overviewLabel: "Drafting", auto: "Strata's choice (on)", overviewAuto: "Strata's choice (on)",
    hint: "drafts several words per step; the answer stays the same · Strata turns it down itself where it does not pay" },
  readerChoice: true,
  pictureHint: () => "on downloads the picture reader file with the model (0.8 GB) and lets Strata place it: on a card of 22 GB and "
    + "more on the card, else on the CPU · on the card: about 2 GB of VRAM · on the CPU: no VRAM",
};

export const nativeKind = (row) => (row && row.native) || null;
export const isOwnPath = (row) => Boolean(row && row.own_path);

/** The engine kind a catalog row runs on; Flash-Next's for a version Strata does not list. */
export function engineOf(row) {
  const kind = row && row.hy41 ? "hy41" : nativeKind(row);
  if (kind) return ENGINES[kind] || { ...NATIVE, id: kind };
  return isOwnPath(row) ? OWN : FLASH;
}

/** The KV formats the form offers for a row on this backend; null when the engine takes none. */
export const kvChoices = (row, backend) => engineOf(row).kv(backend);

/** The most parallel requests a row takes: the build's own figure (Qwen4, Strata 0.2.28), else its engine's. */
export function maxParallel(row) {
  const engine = engineOf(row);
  if (engine.native && row && Number.isInteger(row.parallel_max)) return row.parallel_max;
  return engine.parallelMax;
}

/** What 0 parallel requests means for a row, in the overview and the form's check. */
export function parallelDefault(row) {
  if (maxParallel(row) === 1 || engineOf(row).splitOneRequest || engineOf(row).id === "hy41") return "one at a time";
  return engineOf(row).id === "qwen4" ? "Strata's choice" : "fit to the cards";
}

/**
 * NemoChonk's "Strata's choice" for the drafter: an installed build drafts when its DMTP5 file is on disk (setup put
 * it in the run config; api.py dmtp5_on_disk); one set up by Strata 0.2.35 or for several requests at once (0.2.48) has none
 * and starts without it until on.
 * A build not installed yet follows the card (probe field dmtp5_default).
 */
function nemochonkDrafterAuto(row) {
  if (!row) return "Strata's choice";
  if (row.installed && row.dmtp5_on_disk === false && row.dmtp5_default === true) {
    return "Strata's choice (off: its file is not downloaded, choose on)";
  }
  if (row.installed && row.dmtp5_on_disk === true && row.dmtp5_possible !== false) return "Strata's choice (on)";
  if (row.dmtp5_default === true) return "Strata's choice (on for this card)";
  if (row.dmtp5_default === false) return "Strata's choice (off for this card)";
  return "Strata's choice";
}

/** Muse-Glimmer's "Strata's choice" for the drafter: by the card (native_fit dflash); a downloaded build keeps its last one. */
function glimmerDrafterAuto(row) {
  const fit = (row && row.native_fit) || {};
  if (!row || row.installed || typeof fit.dflash !== "boolean") return "Strata's choice";
  return `Strata's choice (${fit.dflash ? "on" : "off"} for this card)`;
}

/** Does a load fetch Muse-Glimmer's DFlash-2 drafter with this config? Mirrors glimmer_drafts in web/api.py. */
export function glimmerDrafts(row, cfg) {
  if (!row || row.native !== "glimmer") return false;
  return cfg.mtp === "on" || (!cfg.mtp && !row.installed && Boolean(row.native_fit && row.native_fit.dflash === true));
}

/** A drafter text that may depend on the catalog row (NemoChonk's default follows the card). */
export const drafterText = (text, row) => (typeof text === "function" ? text(row) : text);

/**
 * Does a load fetch NemoChonk-Nano-95B-A7B's DMTP5 drafter with this config? On: where the card drafts with it;
 * Strata's choice: only for a build not installed yet, on the cards where Strata 0.2.36 drafts by default (probe
 * fields dmtp5_possible, dmtp5_default). A build installed without the file starts without it and fetches nothing.
 * Mirrors nemochonk_drafts in web/api.py.
 */
export function nemochonkDrafts(row, cfg) {
  if (!row || row.native !== "nemochonk" || cfg.parallel > 1) return false;   // several requests at once: no drafter (0.2.48)
  if (cfg.mtp === "on") return row.dmtp5_possible !== false;
  return !cfg.mtp && row.dmtp5_default === true && !row.installed;
}

/** The drafter line of the overview: [label, text]. */
export function drafterFact(row, mtp) {
  const engine = engineOf(row);
  const d = engine.drafter;
  if (engine.sidecar || d.canTurnOn) return [d.overviewLabel, mtp || drafterText(d.auto, row)];
  if (engine.native) return [d.overviewLabel, mtp === "off" ? "off" : d.overviewAuto || d.auto];
  return [d.overviewLabel, mtp || d.auto];
}

// ---- plain names and groups, like the desktop app (app/host/src/lib/native-catalog.ts, v0.2.27)

export const VERSION_LABELS = { Q2_0: "Fastest", IQ2_XS: "Compact", IQ3_XXS: "Balanced", IQ3_S: "High quality", IQ1_M: "Coding",
  "Gyro-S": "Smallest", "Gyro-M": "Small memory",
  "SQ-64": "Flagship", "SQ-96": "High quality", "SQ-128": "Highest quality", "SQ-20": "Lossless", "SQ-15": "Flagship", "SQ-10": "Compact",
  NVFP4: "NVFP4 (Strata’s version)", "NVFP4-NVIDIA": "NVFP4 (NVIDIA’s version)", "NVFP4-QAD": "NVFP4 (NVIDIA, trained for FP4)",
  // Hy4.1-Flash GGUF builds by AngelSlim (Strata 0.2.43; the others: plainLabel), and the two of Hy4.0, which the app still names
  IQ2_CH: "Compact", IQ2_AH: "Balanced", Q4_K_M: "Full quality",
  Q4_K_M_MTP_Q8_0: "Full model", Q4_K_M_MTP_Q8_0_Prune25: "Less RAM" };
export const EDITIONS = { swift: "Swift 1.5", coder: "Coder", unsloth: "Unsloth", gyro: "Gyro" };
export const GROUPS = [
  { id: "qwen3.8", title: "Qwen3.8-Flash-Next" },
  { id: "qwen3.6", title: "Qwen3.6-35B-A3B" },
];

export function groupOf(row) {
  const text = `${row.family_title || ""} ${row.family || ""}`;
  if (row.family === "qwen4-35b-a3b") return { id: row.family, title: row.family_title || row.family };  // also "35B-A3B"
  if (/qwen3[._-]?6|35b[-_]?a3b/i.test(text)) return GROUPS[1];
  if (["qwen", "swift", "coder", "unsloth", "gyro", "nvfp4"].includes(row.family) || /qwen3[._-]?8|flash.next/i.test(row.family_title || "")) return GROUPS[0];
  return { id: row.family, title: row.family_title || row.family };
}

/** The plain name of a version, or its own name when it has none. */
export function plainLabel(row) {
  if (row.family === "deepseek41") return (row.model || "").replace(/^GSQ-RCO-/, "GSQ-RCO · ");
  // Kujirachan's builds of Muse-Glimmer and NemoChonk (Strata 0.2.41), named like the app
  const chips = /^(GSQ-RCO-)?CHiPS-(.+)$/i.exec(row.model || "");
  if (chips && ["glimmer", "nemochonk"].includes(row.family)) return `Kujirachan CHiPS · ${chips[1] ? "GSQ-RCO " : ""}${chips[2]}`;
  if (row.family === "nemochonk") return (row.model || "").replace(/^GSQ-RCO-/, "GSQ-RCO · ");  // ISTA-DASLab's GGUF builds (0.2.42)
  if (row.family === "glimmer") {  // who made the build, like the app (glimmer-catalog.ts, v0.2.38); its NVFP4 is Unsloth's
    const [, gsq, rest] = /^(GSQ-RCO-)?(.*)$/.exec(row.model || "");
    return `${gsq ? "GSQ-RCO" : rest === "INT4-Q4_K" ? "Meta" : "Unsloth"} · ${rest}`;
  }
  if (row.family === "hy4-flash") {  // Strata 0.2.45: named by who made the build, like the app; IQ3_XXS and IQ3_S are Flash-Next names too
    if (/^GSQ-RCO-/.test(row.model || "")) return row.model.replace(/^GSQ-RCO-/, "GSQ-RCO · ");
    if (["IQ2_M", "IQ3_XXS", "IQ3_S", "IQ4_XS"].includes(row.model)) return `Xylolabs · ${row.model}`;
  }
  if (row.model === "Q4_K_M" && row.family !== "hy4-flash") return row.model;  // Ornith's Q4_K_M is its smallest build
  return VERSION_LABELS[row.model] || row.model;
}

export function versionLabel(row) {
  const label = plainLabel(row);
  const edition = groupOf(row).id === "qwen3.8" ? EDITIONS[row.family] || "" : "";
  return [edition, label === row.model && edition ? "" : label].filter(Boolean).join(" · ");
}

/** Whether a file name carries this build's version. Inkling-2-Mini's SQ-20 is "…-SQv2-20.strata" since Strata 0.2.23. */
export const namesBuild = (file, row) => file.includes(row.model) || file.includes(row.model.replace(/^SQ-/, "SQv2-"));

/**
 * The names of a build's own files (not those the builds share): the ones Strata names for it (build_files), else the
 * ones with the version in their name, and the names an older Strata wrote.
 */
export function ownFileNames(row) {
  const named = row.build_files || [];
  const files = named.length ? named : (row.files || []).map((x) => x.name).filter((n) => namesBuild(n, row));
  return [...files, ...(row.old_files || []).filter((n) => namesBuild(n, row))];
}

/** "Qwen3.8-Flash-Next · Fastest": a row as the lists show it. */
export const rowTitle = (row) => `${groupOf(row).title} · ${versionLabel(row)}`;

// ---- lookups in Strata's catalog

/** The rows `strata launch` can start, in the app's groups. */
export function catalogGroups() {
  const rows = (state.models && state.models.catalog.rows) || [];
  const groups = new Map();
  for (const row of rows) {
    const g = groupOf(row);
    if (!groups.has(g.id)) groups.set(g.id, { ...g, rows: [] });
    groups.get(g.id).rows.push(row);
  }
  const order = GROUPS.map((g) => g.id);
  return [...groups.values()].sort((a, b) => (order.indexOf(a.id) + 1 || 99) - (order.indexOf(b.id) + 1 || 99));
}

export function catalogRow(cfg) {
  if (!state.models || !cfg) return null;
  const rows = state.models.catalog.rows.filter((r) => r.model && r.model.toLowerCase() === (cfg.model || "").toLowerCase());
  return rows.find((r) => r.family === cfg.family) || (rows.length === 1 ? rows[0] : null);
}

/** The config of this name and its file's error, as /api/models lists them; undefined when there is none. */
export const configEntry = (name) => (state.models ? state.models.configs.find((c) => c.name === name) : undefined);

// Strata's catalog says a build has pictures (images); Qwen4-35B-A3B's .strata builds read them only with engine 0.1.75
// and newer (reads_pictures, Strata 0.2.28).
export const readsPictures = (row) => Boolean(row.images) && row.reads_pictures !== false;

// Whether a config reads pictures: the picture reader on, and a build that reads pictures (catalog `images`; without
// a catalog row its setting counts). The chat's picture button and the "pictures" badge next to a config (dashboard,
// Model configs, the config's header; user, 2026-12-05) use this.
export function seesPictures(cfg) {
  if (!cfg || !cfg.vision || cfg.vision === "off") return false;
  const row = catalogRow(cfg);
  return !row || readsPictures(row);
}

export function suggestName(row, context) {
  const model = (row.model || "").toLowerCase().replace(/[^a-z0-9_-]+/g, "_");
  const prefix = row.family && row.family !== "qwen" && !model.startsWith(row.family) ? row.family + "-" : "";
  const name = `${prefix}${model}-${(context || "").toLowerCase()}`.replace(/-+/g, "-").replace(/^[^a-z]+/, "").replace(/-$/, "");
  return NAME_PATTERN.test(name) ? name.slice(0, 48) : "";
}

export function titleOf(cfg, name) {
  if (!cfg) return name;
  const row = catalogRow(cfg);
  if (row && !cfg.model_path) return rowTitle(row);
  return [cfg.family, cfg.model].filter(Boolean).join(" ") || cfg.model_path || name;
}

/** A picture reader's file: "…-Vision.strata", or "mmproj-….gguf" beside a GGUF build. */
export const isPictureFile = (name) => /vision|^mmproj-/i.test(name);

/**
 * GB a native build downloads with these settings: Strata's file list for this computer, changed by the options the
 * config sets (no MTP file with mtp off; Qwen4's PLE table and Loop file, the drafter file of NemoChonk and Muse-Glimmer when it drafts,
 * catalog.py option_files). Mirrors _with_options in web/api.py. The catalog's figure for every other row.
 */
export function downloadGb(row, cfg) {
  if (!row.native || !Array.isArray(row.files) || !row.files.every((x) => typeof x.bytes === "number")) return row.download_gb;
  let files = row.files.filter((x) => cfg.vision !== "off" || !isPictureFile(x.name));
  if (engineOf(row).sidecar && cfg.mtp === "off") files = files.filter((x) => !/-mtp\./i.test(x.name));
  if (row.hy41 && cfg.mtp === "off") files = files.filter((x) => !/dfly/i.test(x.name));
  const extra = row.option_files || {};
  if (nemochonkDrafts(row, cfg) && extra.dmtp5 && typeof extra.dmtp5.bytes === "number") files = [...files, extra.dmtp5];
  if (glimmerDrafts(row, cfg) && extra.dflash && typeof extra.dflash.bytes === "number") files = [...files, extra.dflash];
  const choice = cfg.hy4_engram || cfg.ple;   // Hy4.1-Flash's Engram table (0.2.47), Qwen4's PLE table
  const ple = choice && extra[choice];
  if (ple && ple.replaces) files = [...files.filter((x) => x.name !== ple.replaces && x.name !== ple.name), ple];  // GGUF build: default or bf16 (0.2.32)
  else if (ple) files = [...files.filter((x) => !/-ple-/i.test(x.name)), ple];
  if (cfg.loop === "on" && extra.loop) files = [...files, extra.loop];
  return files.reduce((sum, x) => sum + (x.bytes || 0), 0) / 1e9;
}

/** One family option as the overview shows it: the chosen value, or what an empty one means. */
export function familyOptionText(o, value) {
  if (o.number) return value ? `${value} ${o.unit}` : o.name === "cpu_coexec" ? "off" : "Strata's choice";
  const hit = o.choices.find(([v]) => v === (value || ""));
  return hit ? hit[1] : String(value);
}

export function ramModeLabel(cfg) {
  if (!cfg) return "";
  const mode = RAM_MODES.find((x) => x.id === cfg.ram_mode);
  return cfg.ram_mode === "budget" ? `RAM budget ${cfg.ram_budget_gib} GiB` : (mode ? mode.title : cfg.ram_mode);
}

export function reserveText(cfg) {
  const parts = [];
  if (cfg.vram_reserve_mib !== null && cfg.vram_reserve_mib !== undefined) parts.push(`first card ${cfg.vram_reserve_mib} MiB`);
  if (cfg.vram_reserve_later_mib !== null && cfg.vram_reserve_later_mib !== undefined) parts.push(`later cards ${cfg.vram_reserve_later_mib} MiB`);
  return parts.length ? parts.join(", ") : "Strata's default";
}
