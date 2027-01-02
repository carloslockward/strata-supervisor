// One config's page: its header with load and progress, and the tabs Overview, Chat, Logs and Settings.
import { state, backend } from "../state.js";
import { api, refreshModels } from "../api.js";
import { el, badge, banner, card, cardHead, facts, patch, patchElement } from "../dom.js";
import { GIB, gib } from "../units.js";
import { catalogRow, configEntry, engineOf, kvChoices, FLASH_KV, FAMILY_OPTIONS, drafterFact, draftingOf, familyOptionText,
  parallelDefault, ramModeLabel, reserveText, titleOf } from "../catalog.js";
import { EST, memoryEstimate, conversationCapGib } from "../estimate.js";
import { modelState, stateBadge, picturesBadge, progressOf, progressBlock, ownDownload, loadButton } from "../model-state.js";
import { renderPlan } from "../plan-view.js";
import { setCrumb, showView } from "../shell.js";
import { downloadButton } from "./downloads.js";
import { chatTab } from "./chat.js";
import { configLogsTab } from "./logs.js";
import { settingsForm } from "../settings/form.js";
import { tomlView } from "../toml-view.js";

const TABS = ["overview", "chat", "logs", "settings"];

export function configPage(name, tab) {
  const entry = configEntry(name);
  setCrumb({ text: "Model configs", href: "#/configs" }, { text: name });
  if (!entry) {
    showView(el("section", { class: "card" }, el("div", { class: "empty" }, `There are no settings named ${name}.`)));
    return null;
  }
  tab = tab || "overview";
  let head = el("div");
  const headProgress = el("div", { class: "card-body hidden" });
  const header = el("section", { class: "card" }, head, headProgress);
  const tabs = el("div", { class: "seg" }, ...TABS.map((t) =>
    el("a", { class: "chip" + (t === tab ? " on" : ""), href: `#/configs/${name}/${t}` }, t[0].toUpperCase() + t.slice(1))));
  const body = el("div", { class: "stack" });
  showView(el("div", { class: "stack" }, header, tabs, body));

  function updateHeader() {
    const st = modelState(name);
    head = patchElement(head, cardHead({ title: titleOf(entry.config, name), big: true, extra: [
      el("span", { class: "mono muted" }, name), picturesBadge(entry.config), stateBadge(st), el("div", { class: "grow" }), downloadButton(name, true), loadButton(name, true)] }));
    const prog = st === "loading" ? progressOf(state.activeLaunch) : null;
    const own = st === "loading" ? ownDownload() : null;
    headProgress.classList.toggle("hidden", !prog && !own);
    if (prog || own) patch(headProgress, progressBlock(prog, own));
  }
  updateHeader();
  const inner = tab === "logs" ? configLogsTab(body, name) : tab === "settings" ? settingsTab(body, name, entry)
    : tab === "chat" ? chatTab(body, name, entry) : overviewTab(body, name, entry);
  return {
    update() { updateHeader(); if (inner && inner.update) inner.update(); },
    poll() { if (inner && inner.poll) inner.poll(); },
    unsaved: () => Boolean(inner && inner.unsaved && inner.unsaved()),
  };
}

const mono = (t) => el("span", { class: "mono" }, t);
const unused = () => el("span", { class: "muted" }, "not used by this model");
/** A table of three columns: a label, then two values (estimate and what Strata reported). */
const table3 = (cells) => el("div", { class: "table3" }, ...cells);

function overviewTab(body, name, entry) {
  const cfg = entry.config;
  if (!cfg) {
    body.append(banner("error", entry.error), el("p", {}, "Put the file right under ", el("a", { href: `#/configs/${name}/settings` }, "Settings"), " (TOML View)."));
    return null;
  }
  const row = catalogRow(cfg);
  const engine = engineOf(row);
  const memBody = el("div", { class: "col-12" });
  const memHint = el("span", { class: "hint" });
  let measured = null;
  const checkResult = el("div", { class: "col-8" });
  const checkBtn = el("button", { onclick: runCheck }, "Check download");
  body.append(
    card({ title: "Settings", extra: [el("div", { class: "grow" }), el("a", { href: `#/configs/${name}/settings`, class: "small" }, "Edit")] },
      settingsFacts(cfg, row, name), cfg.notes ? el("p", { class: "muted pre-wrap flush" }, cfg.notes) : null),
    card({ title: "Memory", extra: [memHint] }, memBody),
    card({ title: "Download and warnings", extra: [el("div", { class: "grow" }), checkBtn] },
      el("p", { class: "hint flush" }, "Asks Strata what loading this model would need: how much is still to download, and "
        + "warnings such as a tight fit or a context beyond the trained length. Nothing is downloaded or started."),
      checkResult));

  function renderMemory() {
    const est = memoryEstimate(cfg);
    const live = state.status && state.status.model.active === name;
    const m = measured || {};
    memHint.textContent = !measured ? "not loaded yet" : live ? "measured: running now" : `measured: last run, ${m.started || "?"}`;
    if (est && est.native) {
      if (!measured) memHint.textContent = "Strata's figures";
      patch(memBody, ...nativeMemory(est, m, Boolean(measured), engine));
    } else {
      patch(memBody, ...flashMemory(est, m, cfg, live));
    }
  }
  async function loadMeasured() {
    try { measured = (await api(`/api/logs/${name}`)).memory; } catch (e) { /* keep the last */ }
    renderMemory();
  }
  renderMemory();
  loadMeasured();

  async function runCheck() {
    checkBtn.disabled = true;
    checkResult.replaceChildren(el("span", { class: "muted" }, "Asking Strata…"));
    try { renderPlan(checkResult, await api(`/api/models/${name}/plan`, {})); }
    catch (e) { checkResult.replaceChildren(banner("error", e.message)); }
    finally { checkBtn.disabled = false; }
  }
  // While the model runs, read the engine's figures every 5th poll (about 10 s); once more right after it stops.
  let wasLive = false, polls = 0;
  return {
    poll() {
      const live = Boolean(state.status && state.status.model.active === name && state.status.model.state === "ready");
      if ((live && polls++ % 5 === 0) || (live && !wasLive) || (!live && wasLive)) loadMeasured(); else renderMemory();
      wasLive = live;
    },
  };
}

/** The form, or with "TOML View" on the config's file as text. A file that cannot be read opens as text. */
function settingsTab(body, name, entry) {
  const loaded = state.status && state.status.model.active === name;
  const view = tomlView({
    files: [{ url: `/api/models/${name}/toml`, title: "TOML" }],
    gui: (box) => settingsForm(box, name, configEntry(name)).dirty,
    hint: loaded ? "This model is loaded. Saved changes apply at its next load." : null,
    savedText: "Config saved. Changes apply at the next load.",
    onsaved: () => refreshModels(),
    open: Boolean(entry.error),
  });
  body.append(...view.nodes);
  return { unsaved: view.unsaved };
}

/** The saved settings as a list. Qwen3.6 and the native families skip KV format, RAM mode and VRAM reserve. */
function settingsFacts(cfg, row, name) {
  const engine = engineOf(row);
  const roleText = () => {
    if (!cfg.gpu_roles) return "Strata's choice";
    return cfg.gpu_roles.split(",").map((part) => {
      const [i, r] = part.split("=");
      const g = state.status && state.status.gpus.find((x) => String(x.index) === i);
      return `${r}: card ${i}${g ? " (" + g.name + ")" : ""}`;
    }).join(", ");
  };
  const kvText = () => {
    const list = kvChoices(row, backend());
    if (!list) return unused();
    if (list === FLASH_KV) return mono(cfg.kv);
    const pick = cfg.kv && list.find(([v]) => v === cfg.kv);
    return pick ? mono(cfg.kv) : list[0][1];  // anything else in the file means Strata's default
  };
  return facts([
    ["Model", titleOf(cfg, name)], ["Version", cfg.model ? mono([cfg.family, cfg.model].filter(Boolean).join(" ")) : "—"],
    ["Own model files", cfg.model_path ? mono(cfg.model_path) : "—"], ["Context", mono(cfg.context)],
    ["KV format", kvText()], ["Pictures", cfg.vision],
    drafterFact(row, cfg.mtp),
    ...(draftingOf(row) ? [["Drafter", familyOptionText(draftingOf(row), cfg.drafting)]] : []),
    ["Parallel requests", cfg.parallel || parallelDefault(row)], ["Cards", roleText()],
    ["RAM mode", engine.own ? unused() : ramModeLabel(cfg)],
    ["VRAM reserve", engine.reserveEach && engine.reserveEach(backend()) ? (cfg.vram_reserve_mib != null ? `${cfg.vram_reserve_mib} MiB on each card` : "none")
      : engine.own ? unused() : reserveText(cfg)],
    // the family's own options (FAMILY_OPTIONS), each with Strata's choice when empty
    ...(FAMILY_OPTIONS[engine.id] || []).filter((o) => !o.cudaOnly || backend() === "cuda").map((o) => [o.label, familyOptionText(o, cfg[o.name])]),
    ["Advanced", cfg.extra_set.length ? mono(cfg.extra_set.join(" ")) : "—"],
  ]);
}

/**
 * The native families' memory card. Left: Strata's own placement (hy4_fit / inkling_fit) at the family's default
 * context. Right: the limits Strata's setup gave the engine at the last start (engine_report.py, NATIVE_FLAGS), for this
 * config's own context and cards. Ling-3.2-Air and Qwen4-35B-A3B: no limits on the start line; the engine logs where
 * the experts went (engine_report.py).
 */
function nativeMemory(est, m, measured, engine) {
  const cap = (x) => (typeof x === "number" ? `up to ${gib(x)}` : "—");
  const started = measured && typeof m.started === "string";
  const ssdNow = !started || engine.id === "hy41" ? "—" : m.native_ssd ? "yes, what fits in neither" : typeof m.native_vram_cap_gib === "number" ? "nothing" : "—";
  // A start with a card limit but no RAM limit: Strata left the RAM tier open (every expert planned on the card).
  const seen = (x) => (typeof x === "number" ? `experts ${gib(x)}` : null);
  const ramNow = typeof m.native_ram_cap_gib === "number" ? cap(m.native_ram_cap_gib)
    : started && engine.id !== "hy41" && typeof m.native_vram_cap_gib === "number" ? "no limit set" : seen(m.ram_experts_gib) || "—";
  const what = est.wholeModel ? "Model" : "Experts";
  const rows = [
    [`${what} on the card`, `≈ ${gib(est.onCards)}`, typeof m.native_vram_cap_gib === "number" ? cap(m.native_vram_cap_gib) : seen(m.vram_experts_gib) || "—"],
    [`${what} in RAM`, est.ramFull ? `≈ ${gib(est.inRam)} to ${gib(est.ramFull)}` : `≈ ${gib(est.inRam)}`, ramNow],
    ["Read from the SSD", est.ssd > 0 ? `≈ ${gib(est.ssd)}` : est.ssdMode ? "a part" : "nothing", ssdNow]];
  const text = (est.wholeModel && engine.id === "qwen4"
    ? `What Strata plans for the whole build on this computer (weights, PLE table, context cache), at a context of ${est.contextText}, `
      + "with the PLE table Strata would choose. "
    : engine.id === "glimmer"
    ? "What Strata plans for this build on one card (weights, drafter, picture reader); the context cache comes on top. "
      + "What does not fit on the card is computed by the CPU from RAM: slower. "
    : engine.id === "dsv41"
    ? `What Strata plans for this build on this computer (weights, experts, picture reader), at a context of ${est.contextText}. `
    : engine.id === "nemochonk"
    ? "What Strata plans for the whole build on one card, the biggest (weights, experts, context cache, picture reader), "
      + `at a context of ${est.contextText}. `
      + (est.ramFull ? "RAM: the least it needs, and what the engine takes when it is free, a copy of every expert. " : "")
    : est.wholeModel
    ? `What Strata plans for the whole build on this computer (weights, experts, context cache, picture reader), at a context of ${est.contextText}. `
    : `Where Strata places this build's experts on this computer, at a context of ${est.contextText} `
      + "and with pictures on. The engine, its buffers and the context cache come on top. ")
    + (est.ssd > 0 ? "What does not fit in VRAM and RAM is read from the SSD while the model answers: that is much slower. " : "")
    + (engine.id === "hy4" || engine.id === "hy41" ? "Hy4-Flash also reads its Engram file from the SSD all the time, so it needs a fast SSD. "
      : engine.id === "dsv41" ? "It also reads its Engram table (111 GB) from the SSD all the time, so it needs a fast SSD. " : "")
    + (engine.sidecar
      ? "After a load, the right column shows where the engine put the experts, from its log."
      : engine.id === "nemochonk"
      ? "After a load, the right column shows the RAM Strata let the experts take at that start (it works this out from "
        + "the free RAM at every start). The engine fills the card with experts itself."
      : engine.id === "hy41"
      ? "After a load, the right column shows the VRAM Strata gave the experts at that start."
      : engine.id === "glimmer" || engine.id === "dsv41"
      ? "The engine places the model itself at every start; the Logs page shows its lines."
      : "After a load, the right column shows the limits Strata gave the engine for this config (its context, cards and parallel requests). "
        + "On several cards Strata sets none and the engine places the experts itself.");
  return [
    table3([el("span"), el("b", { class: "small" }, "Strata's plan"), el("b", { class: "small" }, engine.sidecar ? "Seen at the last start" : "Set at the last start"),
      ...rows.flatMap(([k, a, b]) => [el("span", { class: "muted" }, k), mono(a), mono(b)])]),
    el("p", { class: "hint flush" }, text)];
}

/** Flash-Next's and Qwen3.6's memory card: the estimate beside what the engine reported at its last start. */
function flashMemory(est, m, cfg, live) {
  const mGib = (x) => (typeof x === "number" ? gib(x) : "—");
  const measuredTotal = typeof m.ram_experts_gib === "number" ? m.ram_experts_gib + (m.conversation_gib || 0) + EST.baseGib : null;
  const ownPath = Boolean(est && est.ownPath);
  const rows = [
    [ownPath ? "Experts on the main card" : "Experts on the cards", est ? `≈ ${gib(est.onCards)}` : "—", mGib(m.vram_experts_gib)],
    ...(ownPath && est.onPeer > 0 ? [["Experts on the second card", `≈ ${gib(est.onPeer)}`, mGib(m.helper_experts_gib)]] : []),
    ...(ownPath ? [["Context cache (main card)", `≈ ${gib(est.cardCacheGib)}`,
      typeof m.session_gib === "number" ? gib(m.session_gib * (m.sessions || 1)) : "—"]] : []),
    ["Experts in RAM", est ? `≈ ${gib(est.ramExperts[cfg.ram_mode] ?? est.ramExperts.normal)}` : "—", mGib(m.ram_experts_gib)],
    ["Conversation cache", ownPath ? "none on this engine" : `up to ${gib(conversationCapGib())}`, mGib(m.conversation_gib)],
    ["Engine itself", `≈ ${gib(EST.baseGib)}`, "≈ " + gib(EST.baseGib)],
    ["RAM in total", est ? `≈ ${gib(est.total(cfg.ram_mode))}` : "unknown", measuredTotal !== null ? "≈ " + gib(measuredTotal) : "—"],
  ];
  const table = table3([el("span"), el("b", { class: "small" }, "Estimate"), el("b", { class: "small" }, "Strata reported"),
    ...rows.flatMap(([k, a, b], i) => [el("span", { class: i === rows.length - 1 ? "" : "muted" }, k), mono(a), mono(b)])]);
  const usage = state.status && state.status.container_memory;
  const now = live && usage && usage.anon !== undefined ? el("div", { class: "seg inline" }, "Container now:",
    badge(`${gib((usage.anon + usage.shmem) / GIB)} held`, "plain"), badge(`${gib(usage.file_cache / GIB)} file cache`, "plain")) : null;
  return [table, now,
    el("p", { class: "hint flush" }, (ownPath
      ? "This model runs on Strata's own engine path on the main card. When not every expert fits there, the engine keeps all of them in RAM, also with a second card. "
      : "") + "The estimate follows Strata's rules with sizes measured on one card; the real values come from the engine log after a load. "
      + "The file cache (model files read at load) is not counted: the system frees it when RAM is needed.")].filter(Boolean);
}
