// Settings form, section 4 "Memory": the VRAM reserve per card and the RAM mode, with an estimate per mode.
import { state, backend } from "../state.js";
import { el, badge, card } from "../dom.js";
import { GIB, gib } from "../units.js";
import { RAM_MODES } from "../catalog.js";
import { conversationCapGib, engineOrder, ramEstimates } from "../estimate.js";
import { input, explained } from "./fields.js";

const whole = (v, lo, hi) => /^\d+$/.test(v) && Number(v) >= lo && Number(v) <= hi;
const each = (engine) => Boolean(engine.reserveEach && engine.reserveEach(backend()));
const RESERVE_RULE = (v) => v === "" || whole(v, 0, 262144) ? "" : "Empty or a whole number of MiB, 0 to 262144.";

export function memorySection(ctx) {
  const { cfg } = ctx;
  const limits = (state.status && state.status.limits) || {};
  const reserveFirst = el("b", {}, "First card");
  const reserveLater = el("b", {}, "Later cards");
  const reserveFirstExplain = el("i");
  const reserveLaterExplain = el("i");
  const reserveInput = (name) => input({ name, class: "mono", type: "number", min: 0, max: 262144, placeholder: "MiB", value: cfg[name] ?? "" });
  const reserve = reserveInput("vram_reserve_mib");
  const reserveLaterInput = reserveInput("vram_reserve_later_mib");
  const ramTiles = el("div", { class: "tiles two" });
  const ownRamNote = el("div", { class: "banner note hidden" });
  const budgetMax = limits.ram_bytes ? Math.floor((limits.ram_bytes + (limits.swap_bytes || 0)) / GIB) : 4096;
  const budgetDefault = cfg.ram_budget_gib || (limits.ram_bytes ? Math.max(1, Math.floor(limits.ram_bytes / GIB)) : 28);
  const budgetInput = input({ type: "number", name: "ram_budget_gib", class: "budget", min: 1, max: budgetMax, value: budgetDefault });
  // Only with the RAM tiles: the own-path engine has no conversation cache in RAM, and for Hy4-Flash and
  // Inkling-2-Mini Strata does not pass a bigger one (serve/server.py engine_args returns before it).
  const ramHint = el("div", { class: "hint" }, `Estimates include the conversation cache (up to ${gib(conversationCapGib())}) and `
    + "the engine itself, not the file cache the system frees when needed. After a load, the model page shows what Strata reported.");
  const node = card({ num: 4, title: "Memory", hint: "VRAM reserve and RAM" },
    el("div", { class: "fields two" }, explained(reserveFirst, reserve, reserveFirstExplain), explained(reserveLater, reserveLaterInput, reserveLaterExplain)),
    ramTiles, ownRamNote, ramHint);

  const chosenMode = () => ramTiles.querySelector("input[name=ram_mode]:checked");

  function renderRam(selected) {
    const avail = limits.ram_bytes ? el("p", { class: "seg inline" }, "Available:",
      badge(`${Math.floor(limits.ram_bytes / GIB)} GiB RAM`, "plain"), badge(`${Math.floor((limits.swap_bytes || 0) / GIB)} GiB swap`, "plain")) : null;
    if (avail) avail.title = `RAM from the ${limits.ram_from === "container" ? "container limit" : "host"}, swap from the ${limits.swap_from === "container" ? "container limit" : "host"}`;
    ramTiles.replaceChildren(...RAM_MODES.map((m) => {
      const radio = el("input", { type: "radio", name: "ram_mode", value: m.id, checked: m.id === selected, onchange: () => renderRam(m.id) });
      return el("label", { class: "tile" + (m.id === selected ? " on" : "") }, radio,
        el("div", { class: "h" }, el("span", { class: "radio" }), m.title,
          m.id === "budget" ? el("span", { class: "seg inline" }, budgetInput, "GiB") : null,
          el("span", { class: "grow" }), el("span", { class: "badge", "data-est": m.id }), m.slow ? badge("can be slower", "warn") : null),
        el("p", {}, m.text),
        m.id === "budget" ? avail : null);
    }));
    updateEstimates();
  }

  function updateEstimates() {
    const c = ctx.formConfig();
    c.ram_budget_gib = Number(budgetInput.value || 0); // show the budget even while another mode is picked
    const est = ramEstimates(c);
    for (const node of ramTiles.querySelectorAll("[data-est]")) {
      const text = est ? est[node.dataset.est] : (node.dataset.est === "normal" ? "size unknown" : "");
      node.textContent = text;
      node.classList.toggle("hidden", !text);
    }
    ctx.model.refreshPicker();
  }

  function updateReserveLabels() {
    if (each(ctx.engine)) {  // NemoChonk, Muse-Glimmer: one number for every card it uses (catalog.js, ENGINES)
      reserveFirst.textContent = "GPU memory for other apps";
      reserveLater.textContent = "VRAM reserve, later cards";
      return;
    }
    const order = engineOrder(ctx.cards.rolesText());
    const nm = (g) => `card ${g.index} (${g.name})`;
    reserveFirst.textContent = order.length ? `VRAM reserve, ${nm(order[0])}` : "VRAM reserve, first card";
    reserveLater.textContent = order.length > 1 ? `VRAM reserve, ${order.slice(1).map(nm).join(", ")}` : "VRAM reserve, later cards (none with these roles)";
  }

  /**
   * Qwen3.6 and the native families have no RAM modes and no VRAM reserve: their engines place the experts themselves.
   * NemoChonk-Nano-95B-A7B (Strata 0.2.35) and Muse-Glimmer on NVIDIA (0.2.49) take one reserve for every card it uses (engine.reserveEach).
   */
  function sync(engine) {
    const own = engine.own;
    const perCard = each(engine);
    reserve.disabled = own && !perCard;
    reserveLaterInput.disabled = own;
    reserveFirstExplain.textContent = perCard ? "MiB kept free on each card it uses, for the desktop or other programs · empty = none"
      : own ? "not used by this model" : "first card in Strata's order · empty = Strata's default";
    reserveLaterExplain.textContent = own ? "not used by this model" : "later cards · empty = Strata's default";
    updateReserveLabels();
    ramTiles.classList.toggle("hidden", own);
    ramHint.classList.toggle("hidden", own);
    ownRamNote.textContent = engine.ramNote;
    ownRamNote.classList.toggle("hidden", !own);
  }

  const num = (v) => (v === "" ? null : Number(v));
  return {
    node, budgetInput, fields: { reserve, reserveLater: reserveLaterInput, budget: budgetInput },
    renderRam, updateEstimates, updateReserveLabels, sync,
    values(engine) {
      const mode = chosenMode();
      return {
        ram_mode: mode && !engine.own ? mode.value : "normal",
        ram_budget_gib: mode && !engine.own && mode.value === "budget" ? Number(budgetInput.value || 0) : 0,
        vram_reserve_mib: engine.own && !each(engine) ? null : num(reserve.value),
        vram_reserve_later_mib: engine.own ? null : num(reserveLaterInput.value),
      };
    },
    rules: () => [
      [reserve, RESERVE_RULE],
      [reserveLaterInput, RESERVE_RULE],
      [budgetInput, (v) => whole(v, 1, budgetMax) ? "" : `1 to ${budgetMax} GiB, the RAM plus swap this container has.`],
    ],
    wire() {
      for (const n of [reserve, reserveLaterInput, budgetInput]) n.addEventListener("input", updateEstimates);
    },
  };
}
