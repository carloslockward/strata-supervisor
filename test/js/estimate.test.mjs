// The page's pure parts: engine kinds, catalog lookups, roles and memory estimates. No DOM, no npm:
//   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { state } from "../../app/frontend/js/state.js";
import { byBackend, engineOf, kvChoices, maxParallel, parallelDefault, drafterFact, nemochonkDrafts, draftingOf, catalogRow, downloadGb, groupOf, ownFileNames, versionLabel, suggestName,
  FLASH_KV } from "../../app/frontend/js/catalog.js";
import { parseRoles, defaultRoles, engineOrder, memoryEstimate, fitOf, ramEstimates, conversationCapGib, EST,
  PIN_HEADROOM_GIB } from "../../app/frontend/js/estimate.js";
import { contextTokens, GIB } from "../../app/frontend/js/units.js";

const MIB = 1024 ** 2;
const flash = { family: "qwen", model: "Q2_0", experts_gb: 60, folder: "Q2_0" };
const q36 = { family: "qwen36", model: "UD-Q4_K_XL", own_path: true, experts_gb: 18.75,
  context_fit: { fixed_gb: 3, bytes_per_token: 47104 } };
const inkling = { family: "inkling-2-mini", model: "SQ-10", native: "inkling", folder: "inkling-2-mini",
  native_fit: { context: 32768, mode: "cross_tier_ssd", placement: { vram_gb: 10, ram_gb: 5, ssd_gb: 1 } },
  files: [{ name: "Inkling-2-Mini-SQ-10.strata", bytes: 9e9 }, { name: "Inkling-2-Mini-Vision-v2.strata", bytes: 1e9 }] };
const qwen4 = { family: "qwen4-35b-a3b", model: "Compact", native: "qwen4", parallel_max: 1, reads_pictures: false,
  native_fit: { context: 65536, mode: "drive", placement: { vram_gb: 20, ram_gb: 30 } },
  files: [{ name: "Q-Compact.strata", bytes: 8e9 }, { name: "Q-Compact-mtp.strata", bytes: 1e9 }, { name: "Q-PLE-Q8_0.gguf", bytes: 20e9 }],
  option_files: { q4: { name: "Q-PLE-Q4.gguf", bytes: 11e9 } } };

function setup({ gpus = [{ index: 0, name: "A", vram_total_mib: 24576, vram_used_mib: 0 }], ramGib = 48, active = null } = {}) {
  state.models = { configs: [], catalog: { rows: [flash, q36, inkling, qwen4], contexts: [] } };
  state.status = { gpus, model: { active }, checks: { backend: "hip" },
    limits: { ram_bytes: ramGib * GIB, swap_bytes: 8 * GIB, ram_from: "container", swap_from: "host" } };
  state.idleVramUsed = {};
}

test("engine kinds and what they allow", () => {
  setup();
  assert.equal(engineOf(null).id, "flash");
  assert.equal(engineOf(q36).id, "own");
  assert.equal(engineOf(inkling).id, "inkling");
  assert.equal(engineOf({ native: "newkind" }).native, true);  // a kind this UI does not know yet: native rules
  assert.equal(kvChoices(flash, "cuda"), FLASH_KV);
  assert.equal(kvChoices({ native: "hy4" }, "cuda"), null);
  assert.deepEqual(kvChoices(inkling, "hip").map(([v]) => v), ["", "fp16", "fp8"]);
  assert.deepEqual(kvChoices(inkling, "cuda").map(([v]) => v), ["", "fp16", "fp8", "k8v8", "k8v4"]);
  assert.ok(!kvChoices(qwen4, "hip").some(([v]) => v === "fp8"));
  assert.ok(kvChoices(qwen4, "cuda").some(([v]) => v === "fp8"));
  assert.equal(engineOf(inkling).cardLimit("cuda"), 4);
  assert.equal(engineOf(inkling).cardLimit("hip"), 2);
  // Qwen3.6: a second card only on NVIDIA (Strata 0.2.45); the UI reads both rules by backend
  const cards = (row, b) => [byBackend(engineOf(row).oneCard, b), engineOf(row).cardLimit(b)];
  assert.deepEqual(cards(q36, "cuda"), [false, 2]);
  assert.deepEqual(cards(q36, "hip"), [true, 1]);
  assert.match(byBackend(engineOf(q36).cardsNote, "hip"), /one card only/);
  assert.equal(engineOf({ native: "ling32" }).oneCard, true);
  assert.equal(engineOf(inkling).oneCard, false);
});

test("parallel limits: the build's own figure beats the engine's", () => {
  assert.equal(maxParallel(flash), 8);
  assert.equal(maxParallel(inkling), 64);
  assert.equal(maxParallel({ native: "hy4" }), 1);
  assert.equal(maxParallel(qwen4), 1);
  assert.equal(maxParallel({ ...flash, parallel_max: 2 }), 8);  // only native builds bring their own
});

test("Hy4.1-Flash (Strata 0.2.43): cards, formats and a drafter of its own; Hy4.0 keeps its rules", () => {
  setup();
  const hy41 = { family: "hy4-flash", model: "IQ2_CH", native: "hy4", hy41: true, parallel_max: null,
    files: [{ name: "Hy4.1-flash-IQ2_CH-00001-of-00002.gguf", bytes: 62e9 }, { name: "Hy4.1-flash-DFly2.1-Q8_0.gguf", bytes: 1e9 },
      { name: "mmproj-Hy4.1-flash-bf16.gguf", bytes: 2e9 }],
    native_fit: { mode: "near_resident_ssd", context: 131072, placement: { vram_gb: 12, ram_gb: 5, ssd_gb: 6 }, fit: { level: "tight", text: "wants about 64 GB" } } };
  // two NVIDIA or two AMD cards since Strata 0.2.45
  assert.deepEqual(["cuda", "hip", "sycl"].map((b) => [byBackend(engineOf(hy41).oneCard, b), engineOf(hy41).cardLimit(b)]),
    [[false, 2], [false, 2], [true, 1]]);
  assert.deepEqual(kvChoices(hy41, "cuda").map(([v]) => v), ["", "int8", "fp16"]);   // "": Strata takes what its engine can
  assert.equal(maxParallel(hy41), 16);
  assert.equal(parallelDefault(hy41), "one at a time");
  assert.deepEqual(draftingOf(hy41).choices.map(([v]) => v), ["", "mtp"]);
  assert.equal(draftingOf({ family: "hy4-flash", model: "SQ-64", native: "hy4" }), null);
  assert.equal(downloadGb(hy41, { vision: "on", mtp: "" }), 65);
  assert.equal(downloadGb(hy41, { vision: "off", mtp: "off" }), 62);
  state.models.catalog.rows.push(hy41);
  const fit = fitOf({ family: "hy4-flash", model: "IQ2_CH" });
  assert.equal(fit.level, "slow");                 // Strata's own warning, not "fits"
  assert.match(fit.text, /wants about 64 GB/);
});

test("Hy4.1-Flash builds of Strata 0.2.45: names, and the drafter under its other name", () => {
  const name = (model, family = "hy4-flash") => versionLabel({ family, family_title: "Tencent Hy4.1-Flash", model });
  assert.equal(name("GSQ-RCO-IQ2_XXS"), "GSQ-RCO · IQ2_XXS");
  assert.equal(name("IQ3_S"), "Xylolabs · IQ3_S");        // not Flash-Next's "High quality"
  assert.equal(name("IQ2_CH"), "Compact");
  assert.equal(versionLabel({ family: "qwen", family_title: "Qwen3.8-Flash-Next", model: "IQ3_S" }), "High quality");
  const gsq = { family: "hy4-flash", model: "GSQ-RCO-IQ2_XXS", native: "hy4", hy41: true, files: [
    { name: "Hy4.1-flash-GSQ-RCO-IQ2_XXS.gguf", bytes: 44e9 }, { name: "Hy4.1-flash-Engram-BF16.gguf", bytes: 127e9 },
    { name: "dfly-Hy4.1-flash-Q8_0.gguf", bytes: 1e9 }, { name: "mmproj-Hy4.1-flash-Q8_0.gguf", bytes: 1e9 }] };
  assert.equal(downloadGb(gsq, { vision: "off", mtp: "off" }), 171);
  assert.deepEqual(ownFileNames(gsq), ["Hy4.1-flash-GSQ-RCO-IQ2_XXS.gguf"]);
});

test("Qwen3.6 with a second card: it holds experts, the RAM copy stays (Strata 0.2.45)", () => {
  setup({ gpus: [{ index: 0, name: "a", vram_total_mib: 16384 }, { index: 1, name: "b", vram_total_mib: 8192 }] });
  const cfg = { family: "qwen36", model: "UD-Q4_K_XL", context: "32k", kv: "", ram_mode: "normal", gpu_roles: "0=main,1=helper" };
  assert.equal(memoryEstimate(cfg).onPeer, 0);            // AMD: no second card
  state.status.checks.backend = "cuda";
  const two = memoryEstimate(cfg), one = memoryEstimate({ ...cfg, gpu_roles: "0=main,1=off" });
  assert.ok(two.onPeer > 7 && two.onPeer < 7.5);
  assert.equal(one.onPeer, 0);
  assert.equal(two.onCards, one.onCards);
  assert.deepEqual(two.ramExperts, one.ramExperts);
});

test("drafter line of the overview", () => {
  assert.deepEqual(drafterFact(flash, ""), ["Draft layer", "Strata's choice"]);
  assert.deepEqual(drafterFact({ native: "hy4" }, ""), ["Drafter", "on (built into the model file)"]);
  assert.deepEqual(drafterFact(inkling, ""), ["Drafter", "Strata's choice (measured at the first start)"]);
  assert.deepEqual(drafterFact(inkling, "off"), ["Drafter", "off"]);
  assert.deepEqual(drafterFact(qwen4, "on"), ["MTP file", "on"]);
  assert.deepEqual(drafterFact(qwen4, ""), ["MTP file", "Strata's choice (auto)"]);
});

test("catalog lookups, names and download sizes", () => {
  setup();
  assert.equal(catalogRow({ family: "qwen", model: "q2_0" }), flash);
  assert.equal(catalogRow({ family: "", model: "SQ-10" }), inkling);   // unique version: the family may be empty
  assert.equal(groupOf(q36).title, "Qwen3.6-35B-A3B");
  assert.equal(versionLabel(flash), "Fastest");
  const q4 = (family) => versionLabel({ family, family_title: family, model: "Q4_K_M" });
  assert.equal(q4("hy4-flash"), "Full quality");
  assert.equal(q4("ornith"), "Q4_K_M");   // the same name, but Ornith's smallest build
  assert.equal(suggestName(inkling, "32k"), "inkling-2-mini-sq-10-32k");
  assert.equal(downloadGb(inkling, { vision: "on" }), 10);
  assert.equal(downloadGb(inkling, { vision: "off" }), 9);
  assert.equal(downloadGb(qwen4, { vision: "off", mtp: "off", ple: "q4" }), 19);
  // Strata 0.2.32: a GGUF build's PLE table (default or bf16) in place of its shard 2
  const kq = { family: "qwen4-35b-a3b", model: "GSQ-RCO-Q4_K_S", native: "qwen4",
    files: [{ name: "K-00001.gguf", bytes: 20e9 }, { name: "K-00002.gguf", bytes: 22e9 }],
    option_files: { default: { name: "K-00002.gguf", bytes: 22e9, replaces: "K-00002.gguf" },
      bf16: { name: "ngram-BF16.gguf", bytes: 41e9, replaces: "K-00002.gguf" } } };
  assert.equal(downloadGb(kq, { vision: "on" }), 42);
  assert.equal(downloadGb(kq, { vision: "on", ple: "default" }), 42);
  assert.equal(downloadGb(kq, { vision: "on", ple: "bf16" }), 61);
});

test("the drafter by name: Qwen4 and the Coder only", () => {
  assert.deepEqual(draftingOf({ family: "coder" }).choices.map(([v]) => v), ["", "mtp", "dflash2"]);
  assert.deepEqual(draftingOf({ family: "qwen4-35b-a3b" }).choices.map(([v]) => v), ["", "dflash2"]);
  assert.equal(draftingOf({ family: "qwen" }), null);
  assert.equal(draftingOf(null), null);
});

test("card roles: helpers first, main last", () => {
  setup({ gpus: [{ index: 0, name: "small", vram_total_mib: 16384 }, { index: 1, name: "big", vram_total_mib: 24576 }] });
  assert.deepEqual(parseRoles("0=helper, 1=main,"), { 0: "helper", 1: "main" });
  assert.equal(defaultRoles(), "0=helper,1=main");
  assert.deepEqual(engineOrder("0=main,1=helper").map((g) => g.index), [1, 0]);
  assert.deepEqual(engineOrder("0=off,1=main").map((g) => g.index), [1]);
});

test("contexts", () => {
  assert.equal(contextTokens("32k"), 32768);
  assert.equal(contextTokens("1M"), 1048576);
  assert.equal(contextTokens("4096"), 4096);
  assert.equal(contextTokens("nonsense"), 32768);
});

test("Flash-Next estimate follows the cards, the reserve and the other programs' VRAM", () => {
  setup();
  const cfg = { family: "qwen", model: "Q2_0", context: "32k", kv: "int8", parallel: 1, mtp: "", gpu_roles: "0=main",
    vram_reserve_mib: null, ram_budget_gib: 10 };
  const est = memoryEstimate(cfg);
  // one card: 24 GiB less the default reserve and the part after the cache, less dense weights, one session, draft layer
  const session = (121 + 32768 * 13 * 1056 * 1.054 / MIB) / 1024;
  const free = (24576 - EST.reserveMib) / 1024 - EST.afterCacheGib;
  const onCards = free - EST.denseGib - session - EST.mtpGib;
  assert.ok(Math.abs(est.onCards - onCards) < 1e-9);
  assert.equal(est.ramExperts.normal, 60);
  assert.equal(est.ramExperts.budget, 10);
  assert.equal(est.ramExperts["mmap-experts"], 0);
  assert.equal(est.total("normal"), 60 + conversationCapGib() + EST.baseGib);
  // the same card with 4 GiB used by another program while idle holds 4 GiB less
  setup({ gpus: [{ index: 0, name: "A", vram_total_mib: 24576, vram_used_mib: 4096 }] });
  assert.ok(Math.abs(memoryEstimate(cfg).onCards - (onCards - 4)) < 1e-9);
  // with a model loaded, the idle figure counts, not what the loaded model uses now
  setup({ gpus: [{ index: 0, name: "A", vram_total_mib: 24576, vram_used_mib: 20000 }], active: "x" });
  assert.ok(Math.abs(memoryEstimate(cfg).onCards - onCards) < 1e-9);
  assert.equal(memoryEstimate({ family: "nope", model: "nope" }), null);
});

test("conversation cache cap: a quarter of the RAM, at least 8 GiB, at most 128", () => {
  setup({ ramGib: 16 });
  assert.equal(conversationCapGib(), 8);
  setup({ ramGib: 64 });
  assert.equal(conversationCapGib(), 16);
  setup({ ramGib: 1024 });
  assert.equal(conversationCapGib(), 128);
});

test("fit verdicts", () => {
  const cfg = { family: "qwen", model: "Q2_0", context: "32k", kv: "int8", parallel: 1, gpu_roles: "0=main" };
  setup({ ramGib: 256 });
  assert.equal(fitOf(cfg).level, "ok");
  setup({ ramGib: 48 });
  assert.equal(fitOf(cfg).level, "slow");   // more experts than RAM, but cards + RAM + swap hold them
  setup({ ramGib: 8 });
  assert.equal(fitOf(cfg).level, "no");
  // native: Strata's own verdict ("cross_tier_ssd" reads from the SSD)
  setup({ ramGib: 48 });
  assert.equal(fitOf({ family: "inkling-2-mini", model: "SQ-10" }).level, "slow");
  assert.equal(ramEstimates({ family: "inkling-2-mini", model: "SQ-10" }), null);   // no RAM modes
  // own path: every expert in RAM when they do not all fit on the main card, page-locked with headroom
  setup({ ramGib: 48, gpus: [{ index: 0, name: "A", vram_total_mib: 8192 }] });
  const own = fitOf({ family: "qwen36", model: "UD-Q4_K_XL", context: "32k", gpu_roles: "0=main" });
  assert.equal(own.level, "ok");
  assert.match(own.text, new RegExp(`About ${(18.75 + EST.baseGib + PIN_HEADROOM_GIB).toFixed(1)} GiB RAM needed`));
  // without the container's RAM there is no verdict
  state.status.limits = {};
  assert.equal(fitOf(cfg), null);
});

test("Hy4.1-Flash GSQ-RCO: the small Engram table in place of the big one (Strata 0.2.47)", () => {
  const big = { name: "Hy4.1-flash-Engram-BF16.gguf", bytes: 127e9 };
  const row = { family: "hy4-flash", model: "GSQ-RCO-IQ2_XXS", native: "hy4", hy41: true,
    files: [{ name: "Hy4.1-flash-GSQ-RCO-IQ2_XXS.gguf", bytes: 44e9 }, big],
    option_files: { bf16: { ...big, replaces: big.name }, iq4_nl: { name: "Hy4.1-flash-Engram-IQ4_NL.gguf", bytes: 36e9, replaces: big.name } } };
  for (const [choice, gb] of [["", 171], ["bf16", 171], ["iq4_nl", 80]]) assert.equal(downloadGb(row, { vision: "on", mtp: "", hy4_engram: choice }), gb);
});

test("NemoChonk-Nano-95B-A7B: two cards or several requests, the DMTP5 drafter by hand (Strata 0.2.35)", () => {
  const nc = { family: "nemochonk", model: "Compact", native: "nemochonk", folder: "nemochonk",
    native_fit: { context: 131072, mode: "ram_vram_zero_ssd", placement: { vram_gb: 22.5, ram_gb: 14, ssd_gb: 0 } },
    files: [{ name: "NemoChonk-Nano-95B-A7B-Compact.strata", bytes: 38e9 }, { name: "NemoChonk-Nano-95B-A7B-Vision.strata", bytes: 2e9 }],
    option_files: { dmtp5: { name: "NemoChonk-Nano-95B-A7B-DMTP5.strata", bytes: 1e9 } } };
  const engine = engineOf(nc);
  assert.equal(engine.id, "nemochonk");
  assert.equal(engine.startOneCard, undefined);  // both cards
  assert.equal(engine.oneCard, false);
  assert.equal(engine.cardLimit("cuda"), 2);
  assert.equal(maxParallel({ ...nc, parallel_max: 1 }), 1);   // AMD
  assert.equal(maxParallel({ ...nc, parallel_max: 4 }), 4);   // NVIDIA, Strata 0.2.48
  assert.equal(parallelDefault({ ...nc, parallel_max: 4 }), "one at a time");
  assert.equal(engine.splitOneRequest("cuda"), true);
  assert.equal(engine.reserveEach("hip"), true);
  assert.deepEqual(kvChoices(nc, "cuda").map(([v]) => v), ["", "bf16", "q8_0", "fp8", "q4_0"]);   // Strata 0.2.47
  assert.match(byBackend(engine.cardsNote, "cuda"), /second NVIDIA card as helper/);
  assert.match(byBackend(engine.cardsNote, "hip"), /second AMD card/);
  assert.equal(engine.drafter.canTurnOn, true);
  assert.equal(engine.readerChoice, true);
  assert.equal(engineOf({ native: "inkling" }).readerChoice, undefined);
  assert.equal(engineOf({ native: "ling32" }).readerChoice, true);
  assert.deepEqual(drafterFact(nc, ""), ["Drafter", "Strata's choice"]);
  assert.deepEqual(drafterFact(nc, "on"), ["Drafter", "on"]);
  assert.equal(downloadGb(nc, { vision: "on", mtp: "" }), 40);
  assert.equal(downloadGb(nc, { vision: "off", mtp: "on" }), 39);
  // Strata 0.2.36: on by default on the cards that draft with it (probe fields dmtp5_default, dmtp5_possible)
  const drafts = { ...nc, dmtp5_default: true, dmtp5_possible: true };
  assert.deepEqual(drafterFact(drafts, ""), ["Drafter", "Strata's choice (on for this card)"]);
  assert.deepEqual(drafterFact({ ...nc, dmtp5_default: false }, ""), ["Drafter", "Strata's choice (off for this card)"]);
  assert.equal(downloadGb(drafts, { vision: "on", mtp: "" }), 41);
  assert.equal(downloadGb(drafts, { vision: "on", mtp: "off" }), 40);
  assert.equal(downloadGb({ ...nc, dmtp5_default: false, dmtp5_possible: false }, { vision: "on", mtp: "on" }), 40);
  assert.equal(nemochonkDrafts(drafts, { mtp: "" }), true);
  assert.equal(nemochonkDrafts(drafts, { mtp: "on", parallel: 2 }), false);   // no drafter with several requests
  // the plan's RAM is the least; the engine takes a copy of every expert when there is room (probe field ram_full_gb)
  const cfg = { family: "nemochonk", model: "Compact", context: "32k", gpu_roles: "0=main" };
  const fitWith = (extra) => {
    state.models = { configs: [], catalog: { rows: [{ ...nc, native_fit: { ...nc.native_fit, ...extra } }] } };
    state.status = { gpus: [], limits: { ram_bytes: 30 * GIB, swap_bytes: 0, ram_from: "container" }, model: {} };
    return fitOf(cfg);
  };
  assert.equal(fitWith({ ram_full_gb: 25.7 }).level, "ok");
  assert.match(fitWith({ ram_full_gb: 25.7 }).text, /at least 14(\.0)? GiB in RAM \(the engine takes up to 25\.7 GiB/);
  assert.doesNotMatch(fitWith({}).text, /at least/);
  assert.equal(nemochonkDrafts(nc, { mtp: "" }), false);
  // an installed build: its DMTP5 file on disk decides (set up by Strata 0.2.35: none, so it starts without it)
  assert.deepEqual(drafterFact({ ...drafts, installed: true, dmtp5_on_disk: false }, ""),
    ["Drafter", "Strata's choice (off: its file is not downloaded, choose on)"]);
  assert.deepEqual(drafterFact({ ...drafts, installed: true, dmtp5_on_disk: true }, ""), ["Drafter", "Strata's choice (on)"]);
  assert.deepEqual(drafterFact({ ...drafts, installed: true, dmtp5_on_disk: false }, "off"), ["Drafter", "off"]);
  assert.equal(nemochonkDrafts({ ...drafts, installed: true }, { mtp: "" }), false);
  assert.equal(nemochonkDrafts({ ...drafts, installed: true }, { mtp: "on" }), true);
  assert.equal(draftingOf(nc), null);
});

test("Muse-Glimmer 1.5 30B: one card or two, its files, names and verdicts (Strata 0.2.38)", () => {
  const fit = (extra) => ({ context: 131072, mode: "resident", feasible: true, dflash: true, placement: { vram_gb: 16, ram_gb: 1.9, ssd_gb: 0 }, ...extra });
  const row = (model, extra) => ({ family: "glimmer", family_title: "Meta Muse-Glimmer 1.5 30B", model, native: "glimmer", folder: "glimmer",
    files: [{ name: `Muse-Glimmer-1.5-30B-${model}.gguf`, bytes: 13e9 }, { name: "mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf", bytes: 2e9 }],
    build_files: [`Muse-Glimmer-1.5-30B-${model}.gguf`],
    option_files: { dflash: { name: "dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf", bytes: 1e9 } }, native_fit: fit(extra) });
  const gl = row("GSQ-RCO-IQ3_S");
  const engine = engineOf(gl);
  assert.equal(engine.id, "glimmer");
  // Strata 0.2.49: up to 8 NVIDIA cards, several requests on them, a VRAM reserve; AMD as before
  assert.deepEqual(["cuda", "hip"].map((b) => [engine.cardLimit(b), engine.splitOneRequest(b), engine.reserveEach(b)]), [[8, false, true], [2, true, false]]);
  assert.match(byBackend(engine.cardsNote, "hip"), /one request at a time/);
  assert.equal(parallelDefault(gl), "one at a time");
  assert.equal(engine.startOneCard, true);
  assert.equal(maxParallel(gl), 64);
  assert.deepEqual(kvChoices(gl, "cuda").map(([v]) => v), ["", "fp16", "q8_0", "q5_0", "q4_1", "nvfp4", "q4_0"]);
  assert.equal(downloadGb(gl, { vision: "on", mtp: "" }), 16);
  assert.equal(downloadGb(gl, { vision: "off", mtp: "" }), 14);
  assert.equal(downloadGb(gl, { vision: "off", mtp: "off" }), 13);
  assert.equal(downloadGb({ ...gl, installed: true }, { vision: "off", mtp: "" }), 13);
  assert.deepEqual(drafterFact(gl, ""), ["Drafter", "Strata's choice (on for this card)"]);
  assert.deepEqual(drafterFact({ ...gl, installed: true }, ""), ["Drafter", "Strata's choice"]);
  assert.equal(versionLabel(gl), "GSQ-RCO · IQ3_S");
  assert.equal(versionLabel(row("NVFP4")), "Unsloth · NVFP4");
  assert.equal(versionLabel(row("INT4-Q4_K")), "Meta · INT4-Q4_K");
  // Kujirachan's builds (Strata 0.2.41), named like Strata's app; NemoChonk's plain builds keep their names
  assert.equal(versionLabel(row("GSQ-RCO-CHiPS-IQ3_S")), "Kujirachan CHiPS · GSQ-RCO IQ3_S");
  assert.equal(versionLabel(row("CHiPS-NVFP4")), "Kujirachan CHiPS · NVFP4");
  const nemo = (model) => versionLabel({ family: "nemochonk", family_title: "NemoChonk-Nano-95B-A7B", model, native: "nemochonk" });
  assert.equal(nemo("CHiPS-Compact"), "Kujirachan CHiPS · Compact");
  assert.equal(nemo("Ultra"), "Ultra");
  assert.equal(nemo("GSQ-RCO-IQ3_S"), "GSQ-RCO · IQ3_S");  // ISTA-DASLab's GGUF builds (Strata 0.2.42)
  // the shared picture reader has "Q8_0" in its name: it does not make the Q8_0 build "on disk"
  assert.deepEqual(ownFileNames(row("Q8_0")), ["Muse-Glimmer-1.5-30B-Q8_0.gguf"]);
  const verdict = (extra) => {
    state.models = { configs: [], catalog: { rows: [row("Q8_0", extra)] } };
    state.status = { gpus: [], limits: { ram_bytes: 32 * GIB, swap_bytes: 0, ram_from: "container" }, model: {} };
    return fitOf({ family: "glimmer", model: "Q8_0", context: "32k", gpu_roles: "" });
  };
  assert.equal(verdict().level, "ok");
  assert.equal(verdict({ mode: "hybrid_cpu_ffn" }).label, "partly on CPU");
  assert.equal(verdict({ mode: "hybrid_cpu_ffn", feasible: false }).level, "no");
});

test("Muse-Glimmer 1.5 30B: AMD cards read pictures where the person says (Strata 0.2.39)", () => {
  const hint = (backend) => engineOf({ native: "glimmer" }).pictureHint({ native_fit: { backend } });
  assert.equal(hint("hip"), hint("cuda"));
});

test("DeepSeek-V4.1-Flash-1214: files, cards, names and verdicts (Strata 0.2.40)", () => {
  const row = (extra) => ({ family: "deepseek41", family_title: "DeepSeek-V4.1-Flash-1214", model: "GSQ-RCO-IQ1_S", native: "dsv41",
    folder: "deepseek41", files: [{ name: "a-GSQ-RCO-IQ1_S-00001-of-00005.gguf", bytes: 104e9 }, { name: "x-Engram-IQ4_NL.gguf", bytes: 111e9 },
      { name: "dspark-x.gguf", bytes: 8e9 }, { name: "mmproj-x.gguf", bytes: 1e9 }], build_files: ["a-GSQ-RCO-IQ1_S-00001-of-00005.gguf"],
    native_fit: { context: 131072, mode: "hybrid_ram_vram", feasible: true, placement: { vram_gb: 22, ram_gb: 20, ssd_gb: 0 }, ...extra } });
  const ds = row();
  assert.equal(engineOf(ds).id, "dsv41");
  assert.equal(engineOf(ds).cardLimit("cuda"), Infinity);
  assert.equal(maxParallel(ds), 1);
  assert.equal(kvChoices(ds, "cuda"), null);
  assert.equal(versionLabel(ds), "GSQ-RCO · IQ1_S");
  assert.equal(downloadGb(ds, { vision: "on", mtp: "" }), 224);
  assert.equal(downloadGb(ds, { vision: "off", mtp: "off" }), 223);      // setup fetches the drafter also with off
  assert.deepEqual(drafterFact(ds, ""), ["Drafter", "Strata's choice (on)"]);
  assert.deepEqual(drafterFact(ds, "off"), ["Drafter", "off"]);
  const verdict = (extra) => {
    state.models = { configs: [], catalog: { rows: [row(extra)] } };
    state.status = { gpus: [], limits: { ram_bytes: 48 * GIB, swap_bytes: 0, ram_from: "container" }, model: {} };
    return fitOf({ family: "deepseek41", model: "GSQ-RCO-IQ1_S", context: "32k", gpu_roles: "" });
  };
  assert.equal(verdict().level, "ok");
  assert.equal(verdict({ mode: "ssd_spill" }).label, "SSD reads");
  assert.equal(verdict({ mode: "ssd_spill", feasible: false }).label, "card too small");
});

test("what 0 parallel requests means follows the engine", () => {
  assert.equal(parallelDefault({ family: "glimmer", model: "Q8_0", native: "glimmer", parallel_max: 64 }), "one at a time");
  assert.equal(parallelDefault(qwen4), "one at a time");                                  // this build takes one
  assert.equal(parallelDefault({ ...qwen4, parallel_max: 64 }), "Strata's choice");
  assert.equal(parallelDefault(flash), "fit to the cards");
});
