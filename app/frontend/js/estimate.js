// Memory estimates and the fit verdict of the version picker, and the card roles they assume. No DOM here, so the
// tests run it in Node (test/js).
import { backend, state } from "./state.js";
import { RAM_MODES, catalogRow, nativeKind, isOwnPath } from "./catalog.js";
import { GIB, GB_PER_GIB, gib, contextTokens } from "./units.js";

// RAM estimate, all in GiB. The rules come from Strata's docs (AMD_HIP_PERFORMANCE.md: the resident RAM mode keeps the
// complement of the static GPU cache plus the prompt path's lendable slots in RAM) and the desktop app's native-fit.ts
// (KV cache per session). The sizes are what the engine logged for coder IQ1_M on the RX 7900 XTX (engine 0.1.55,
// 2026-11-07); other cards and engines can differ, so the model page also shows the measured values after a load.
export const EST = {
  denseGib: 2.4,          // dense weights and buffers on the cards (measured 2.3 GiB)
  mtpGib: 1.03,           // draft layer 839 MiB + draft head 218 MiB
  reserveMib: 700,        // the engine's default VRAM reserve
  afterCacheGib: 0.25,    // "256 MiB for what is allocated after the cache"
  sessions: 3,            // slot sessions when parallel is 0 (the engine chose 3)
  lendShare: 0.22,        // part of the GPU cache that stays in RAM as well (3.39 of 15.44 GiB)
  conversationGib: 8,     // conversation cache the engine sizes itself, "sized from the free RAM", at most 8 GiB
  baseGib: 1.5,           // the engine's own process memory (anon)
};
// Bytes per token and layer of the KV cache by format, 13 attention layers, 5.4 % overhead, 121 MiB per session
// (app/host/src/lib/native-fit.ts, cacheGb; apps/ up to Strata 0.2.13).
const KV_BYTES = { fp16: 2112, int8: 1056, q4_0: 576, k8v4: 816 };
// Own-path families (Qwen3.6-35B-A3B, Strata 0.2.16 and later): the recurrent state of one more session (setup.py,
// OWN_PATH_FAMILIES "state_gb" 0.07 GB). Their cache size per token comes from the catalog.
const OWN_PATH_STATE_GIB = 0.07e9 / GIB;
// Qwen3.6's context cache per token (own_path_fit.BYTES_PER_TOKEN): fp32 K and V of 11 layers (45,056 B) plus one fp16
// copy for the prompt attention (2,048 B). --kv narrows the first part.
const Q36_KV_SHARE = { fp16: 0.5, fp8: 0.25 };
const Q36_PROMPT_COPY_BYTES = 2048;
// Strata page-locks the RAM copy only with this much RAM to spare (AMD_HIP_PERFORMANCE.md: "uses 4 GiB of headroom").
export const PIN_HEADROOM_GIB = 4;

const gpus = () => (state.status ? state.status.gpus : []);

// ---- card roles ("0=main,1=helper", the text --gpu-roles takes)

export function parseRoles(text) {
  const roles = {};
  for (const part of (text || "").split(",")) {
    const [i, r] = part.split("=").map((x) => (x || "").trim());
    if (i !== "" && r) roles[i] = r;
  }
  return roles;
}

export function defaultRoles() {
  // Without Strata's speed rule: the card with the most VRAM is main, the others helpers (IMPLEMENTATION.md, 6).
  const sorted = [...gpus()].sort((a, b) => (b.vram_total_mib || 0) - (a.vram_total_mib || 0));
  const roles = Object.fromEntries(sorted.map((g, i) => [g.index, i === 0 ? "main" : "helper"]));
  return gpus().map((g) => `${g.index}=${roles[g.index]}`).join(",");
}

/** The roles an estimate assumes. For Strata's choice (no roles saved) the usual default: biggest card main, others helpers. */
export function estimateRoles(rolesText) {
  return rolesText || (gpus().length ? defaultRoles() : "");
}

export function engineOrder(rolesText) {
  // Strata passes the helpers first and the main card last (IMPLEMENTATION.md, 6, "How the desktop app does it").
  const roles = parseRoles(rolesText);
  const byIndex = Object.fromEntries(gpus().map((g) => [String(g.index), g]));
  const pick = (role) => Object.keys(roles).filter((i) => roles[i] === role).map((i) => byIndex[i]).filter(Boolean);
  return [...pick("helper"), ...pick("main")];
}

// ---- estimates

function sessionGib(cfg) {
  const bytes = KV_BYTES[cfg.kv] || KV_BYTES.int8;
  return (121 + contextTokens(cfg.context) * 13 * bytes * 1.054 / 2 ** 20) / 1024;
}

/** Other programs' VRAM on a card: measured now when nothing is loaded, else the last value seen while idle. */
function othersMib(g) {
  return !(state.status && state.status.model.active) ? (g.vram_used_mib || 0) : (state.idleVramUsed[g.index] || 0);
}

/**
 * Qwen3.6-35B-A3B and other families with an engine path of their own (Strata's strata_control/own_path_fit.py and
 * setup.py, install_own_path, v0.2.17): the main card holds a fixed part (dense weights,
 * buffers, staging) and the context cache of each session; the experts get what is left. When they do not all fit,
 * the engine keeps a copy of every expert in RAM (its "hybrid" mode), also with a second card, which holds more of them
 * (Strata 0.2.45, --peer-device, one helper on NVIDIA; 600 MiB stay free there, --peer-reserve-mib). No RAM modes, no VRAM reserve, no KV format.
 */
function ownPathEstimate(cfg, row, experts) {
  const fit = row.context_fit || {};
  const roles = parseRoles(estimateRoles(cfg.gpu_roles));
  const main = gpus().find((g) => roles[g.index] === "main");
  // Parallel 0: Strata fits the sessions to the card; it started 3 on the RX 7900 XTX at 32K (2026-11-20), as for Flash-Next.
  const sessions = cfg.parallel || EST.sessions;
  const full = fit.bytes_per_token || 0;
  const share = Q36_KV_SHARE[cfg.kv] || 1;
  const perToken = full > Q36_PROMPT_COPY_BYTES ? (full - Q36_PROMPT_COPY_BYTES) * share + Q36_PROMPT_COPY_BYTES : full;
  const cacheGib = (contextTokens(cfg.context) * perToken) / GIB;
  const extraStateGib = (sessions - 1) * OWN_PATH_STATE_GIB;
  let onCards = 0;
  if (main && typeof fit.fixed_gb === "number") {
    const card = ((main.vram_total_mib || 0) - othersMib(main)) / 1024;
    onCards = Math.min(experts, Math.max(0, card - fit.fixed_gb - sessions * cacheGib - extraStateGib));
  }
  const inRam = onCards >= experts ? 0 : experts;
  const helpers = gpus().filter((g) => roles[g.index] === "helper");
  const onPeer = backend() === "cuda" && helpers.length === 1
    ? Math.min(experts - onCards, Math.max(0, ((helpers[0].vram_total_mib || 0) - othersMib(helpers[0]) - 600) / 1024)) : 0;
  const ramExperts = Object.fromEntries(RAM_MODES.map((m) => [m.id, inRam]));
  // No conversation cache in RAM: that is Flash-Next's engine (generate.cpp); strata-q36 has none (measured 2026-11-20:
  // UD-Q4_K_XL held 19.2 GiB in the container with 18.75 GiB of experts pinned).
  return { experts, onCards, onPeer, ramExperts, conversation: 0, base: EST.baseGib, ownPath: true,
    cardCacheGib: sessions * cacheGib, total: () => inRam + EST.baseGib };
}

/**
 * Hy4-Flash and Inkling-2-Mini: Strata's own placement for this computer (strata_mcp.py, model_table: hy4_fit.place and
 * inkling_fit.place), at the family's default context and with pictures on. It does not follow this form's cards or
 * context: the rules have many cases (unified memory, rank cuts, the engine's own plan beyond 20K), so they are not
 * copied here. null when Strata gave no placement (it needs to know the RAM).
 */
function nativeEstimate(row) {
  const fit = row.native_fit || {};
  const p = fit.placement;
  if (!p || typeof p.vram_gb !== "number") return null;
  const n = typeof fit.context === "number" ? fit.context : null;
  // Qwen4-35B-A3B (strata_mcp.py qwen4_fit_row) and NemoChonk-Nano-95B-A7B (nemochonk_fit_row, Strata 0.2.35): what
  // the whole build needs on the card and in RAM, in GiB (NemoChonk for one card; its RAM part: the experts not on the card
  // and the picture reader on the CPU), and a mode word ("drive", "cross_tier_ssd": part is read from the SSD). The others:
  // where the experts go, in GB. Muse-Glimmer 1.5 30B (glimmer_fit.fit_row, Strata 0.2.38), a dense model: weights,
  // drafter and picture reader in GiB, for one card (catalog.py one_card_fit); "hybrid_cpu_ffn": some layers' feed-
  // forward parts are computed on the CPU, never read from the SSD. DeepSeek-V4.1-Flash-1214 (dsv41_fit.fit_row, 0.2.39):
  // the model in GiB without its Engram table, which is read from the SSD all the time; "ssd_spill": experts too.
  const whole = ["qwen4", "nemochonk", "glimmer", "dsv41"].includes(row.native);
  const scale = whole ? 1 : GB_PER_GIB;
  return { native: row.native, onCards: p.vram_gb / scale, inRam: (p.ram_gb || 0) / scale, ssd: (p.ssd_gb || 0) / scale,
    wholeModel: whole, ssdMode: ["cross_tier_ssd", "drive", "ssd_spill"].includes(fit.mode),
    // NemoChonk: what its engine takes in RAM when there is room, a copy of every expert (catalog.py nemochonk_one_card_fit)
    ramFull: typeof fit.ram_full_gb === "number" ? fit.ram_full_gb / scale : null,
    // Hy4.1-Flash (Strata 0.2.43): Strata's own words when this computer has less RAM than the build wants
    tight: fit.fit && fit.fit.level === "tight" ? fit.fit.text || "" : null,
    cpuPart: fit.mode === "hybrid_cpu_ffn", tooBig: fit.feasible === false,
    mode: fit.mode || "", contextText: n ? (n % 1024 === 0 ? `${n / 1024}K` : String(n)) : "its default" };
}

/**
 * The most RAM the conversation cache (parked conversations) can take, in GiB. The engine sizes it itself from the free
 * RAM after the load, at most 8 GiB. Since Strata v0.2.22 (#7044, strata_control/conversation_cache_size.py) Control
 * passes a bigger one on a PC with a lot of RAM: 40 % of the free RAM left after the model, at most a quarter of the
 * RAM (inside a container its limit) and 128 GiB, and only when that is above 8 GiB. So the cap is a quarter of the
 * RAM, never below the engine's own 8 GiB. Not for Hy4-Flash and Inkling-2-Mini (their engines are left out there).
 */
export function conversationCapGib() {
  const ram = state.status && state.status.limits && state.status.limits.ram_bytes;
  return ram ? Math.max(EST.conversationGib, Math.min(ram / GIB / 4, 128)) : EST.conversationGib;
}

/** Where the experts of these settings would go, in GiB. null when the version is not in Strata's list. */
export function memoryEstimate(cfg) {
  const row = catalogRow(cfg);
  if (nativeKind(row)) return nativeEstimate(row);
  let experts = null;
  if (row && typeof row.experts_gb === "number" && row.experts_gb > 0) experts = row.experts_gb;
  else if (row && typeof row.memory_gb === "number" && row.memory_gb > 1) experts = row.memory_gb - 1;
  if (experts === null) return null;
  if (isOwnPath(row)) return ownPathEstimate(cfg, row, experts);
  const cards = engineOrder(estimateRoles(cfg.gpu_roles));
  let free = 0;
  cards.forEach((g, i) => {
    const others = othersMib(g);
    const reserve = (i === 0 ? cfg.vram_reserve_mib : cfg.vram_reserve_later_mib) ?? EST.reserveMib;
    free += Math.max(0, ((g.vram_total_mib || 0) - others - reserve) / 1024 - EST.afterCacheGib);
  });
  const sessions = (cfg.parallel || EST.sessions) * sessionGib(cfg);
  const mtp = cfg.mtp === "off" ? 0 : EST.mtpGib;
  const onCards = cards.length ? Math.min(experts, Math.max(0, free - EST.denseGib - sessions - mtp)) : 0;
  const ramExperts = {
    "normal": experts,
    "resident-experts": Math.min(experts, Math.max(0, experts - onCards * (1 - EST.lendShare))),
    "budget": Math.min((cfg.ram_budget_gib || 0), experts),
    "mmap-experts": 0,
  };
  const conversation = conversationCapGib();
  return { experts, onCards, ramExperts, conversation, base: EST.baseGib,
    total: (mode) => ramExperts[mode] + conversation + EST.baseGib };
}

/**
 * Does a model fit this container with these settings (cards, context, reserve)? Measured against what the
 * container may use: its memory limit and swap limit, the host's values only when the container has no limit.
 *   ok:   the experts fit on the cards and in RAM ("Only what no card holds"), nothing is read from the SSD
 *   slow: runs only with "RAM budget" or "From the model files", so part of the experts is read from the SSD
 *   no:   the experts that do not fit on the cards are more than the container's RAM and swap together
 * null when the version or the container's RAM is unknown.
 */
export function fitOf(cfg) {
  const limits = (state.status && state.status.limits) || {};
  if (!limits.ram_bytes) return null;
  const est = memoryEstimate({ ...cfg, ram_mode: "resident-experts" });
  if (!est) return null;
  const ram = limits.ram_bytes / GIB, swap = (limits.swap_bytes || 0) / GIB;
  const where = `${limits.ram_from === "container" ? "container limit" : "host, no container limit"}`;
  if (est.native) {
    // Strata's verdict (hy4_fit.mode / inkling_fit.mode): nothing, a little or much read from the SSD.
    const text = est.wholeModel
      ? `Strata's plan at ${est.contextText}: ${gib(est.onCards)} on the card, ${est.ramFull ? "at least " : ""}${gib(est.inRam)} in RAM`
        + `${est.ramFull ? ` (the engine takes up to ${gib(est.ramFull)} when it is free: a copy of every expert)` : ""}`
        + `${est.ssdMode ? ", part read from the SSD" : ""}; RAM ${gib(ram)} (${where}).`
      : `Strata's placement at ${est.contextText}: ${gib(est.onCards)} of experts on the card, ${gib(est.inRam)} in RAM, `
      + `${gib(est.ssd)} read from the SSD; RAM ${gib(ram)} (${where}).`;
    if (est.native === "glimmer") {
      if (est.tooBig || est.inRam > ram) return { level: "no", label: "too big", text: `${text} It does not fit in both together.` };
      return est.cpuPart ? { level: "slow", label: "partly on CPU", text: `${text} What does not fit on the card is computed on the CPU: slower.` }
        : { level: "ok", label: "fits", text };
    }
    if (est.native === "dsv41" && est.tooBig) {
      return { level: "no", label: "card too small", text: `${text} Strata asks for a card with 12 GB or more.` };
    }
    if (est.tight !== null) return { level: "slow", label: "SSD reads", text: `${text} ${est.tight}`.trim() };
    if (est.inRam > ram) {
      return { level: "slow", label: "SSD reads",
        text: text + " Strata counted more RAM than this container has, so more is read from the SSD." };
    }
    return est.ssdMode ? { level: "slow", label: "SSD reads", text } : { level: "ok", label: "fits", text };
  }
  if (est.ownPath) {
    // No SSD mode on this engine path: the experts that no card holds must fit in RAM (page-locked, swap does not help).
    const inRam = est.ramExperts.normal;
    const need = inRam + est.base + (inRam ? PIN_HEADROOM_GIB : 0);
    const text = inRam
      ? `About ${gib(need)} RAM needed: every expert is kept in RAM (${gib(inRam)}) because not all fit on the main card, `
        + `engine ${gib(est.base)}, ${PIN_HEADROOM_GIB} GiB headroom; RAM ${gib(ram)} (${where}).`
      : `Every expert fits on the main card (${gib(est.onCards)}); about ${gib(need)} RAM for the engine; RAM ${gib(ram)} (${where}).`;
    return need <= ram ? { level: "ok", label: "fits", text } : { level: "no", label: "too big", text };
  }
  const need = est.ramExperts["resident-experts"] + est.base + PIN_HEADROOM_GIB;
  const text = `About ${gib(need)} RAM needed without SSD reads (experts ${gib(est.ramExperts["resident-experts"])}, engine ${gib(est.base)}, `
    + `${PIN_HEADROOM_GIB} GiB headroom); RAM ${gib(ram)} (${where}), swap ${gib(swap)}.`;
  if (need <= ram) return { level: "ok", label: "fits", text };
  if (est.experts - est.onCards > ram + swap) return { level: "no", label: "too big", text };
  return { level: "slow", label: "SSD reads", text };
}

/** Badge text per RAM mode for the form's tiles. */
export function ramEstimates(cfg) {
  const est = memoryEstimate(cfg);
  if (!est || est.native) return null;  // the native families have no RAM modes
  const out = {};
  for (const m of RAM_MODES) out[m.id] = m.id === "mmap-experts" ? `≈ ${gib(est.total(m.id))} RAM + file cache` : `≈ ${gib(est.total(m.id))} RAM`;
  return out;
}
