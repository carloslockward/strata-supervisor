// Settings form, section 2 "Run": context, KV format, pictures, drafter, parallel requests and the family's basic
// options. What each field offers follows the chosen version's engine (catalog.js, ENGINES).
import { backend } from "../state.js";
import { el, card, field } from "../dom.js";
import { DFLASH2_HINT, FLASH_KV, draftingOf, drafterText, maxParallel, parallelDefault } from "../catalog.js";
import { contextText, contextTokens } from "../units.js";
import { input, select, explained, familyFields } from "./fields.js";

const CONTEXT_RE = /^(\d{1,8}|\d{1,5}[kKmM])$/;
const CONTEXT_HINT = "e.g. 32k, 128k or tokens";
const whole = (v, lo, hi) => /^\d+$/.test(v) && Number(v) >= lo && Number(v) <= hi;
const short = (n) => (n % 1048576 === 0 ? `${n / 1048576}M` : n % 1024 === 0 ? `${n / 1024}K` : String(n));

export function runSection(ctx) {
  const { cfg, cat } = ctx;
  // The KV format asked for, kept while the list changes with the version (sync): the one picked here, else the saved one
  // while the engine stays the same. A new config and another engine start with that engine's default.
  let kvPicked = null, savedEngine = null;

  const contexts = el("datalist", { id: "dl-contexts" },
    ...(cat.contexts.length ? cat.contexts.map(contextText) : ["32k", "64k", "128k", "256k"]).map((x) => el("option", { value: x })));
  const context = input({ name: "context", class: "mono", list: "dl-contexts", value: cfg.context });
  const kv = select("kv", cfg.kv, FLASH_KV);
  const vision = select("vision", cfg.vision, [["off", "off"], ["on", "on"], ["gpu", "on, reader on the card"], ["cpu", "on, reader on the CPU"]]);
  const mtp = select("mtp", cfg.mtp, [["", "Strata's choice"], ["on", "on"], ["off", "off (saves about 1 GB VRAM, slower)"]]);
  const parallel = input({ name: "parallel", class: "mono", type: "number", min: 0, max: 8, value: cfg.parallel });
  const ctxExplain = el("i", {}, CONTEXT_HINT);
  const kvExplain = el("i");
  const visionExplain = el("i");
  const mtpLabel = el("b", {}, "Draft layer (MTP)");
  const mtpExplain = el("i");
  const parallelExplain = el("i", {}, "0 = fit to the cards");
  // Several requests at once and several cards, which Strata's engine cannot do together. The form changes neither: the warning
  // stays until the user sets the requests back or switches cards off (user, 2026-12-31).
  const requestsWarn = el("div", { class: "banner warn hidden" }, "Strata Supervisor warning: This model takes several requests at once on one "
    + "card only, that is a limit of Strata's engine. Set “Parallel requests” to 0 or 1, or leave only one card on in section 3.");
  const tooManyCards = () => ctx.engine.splitOneRequest && ctx.engine.splitOneRequest(backend()) && Number(parallel.value) > 1 && whole(parallel.value, 0, maxParallel(ctx.row))
    && ctx.cards.inUse() > 1;
  const updateRequestsWarn = () => requestsWarn.classList.toggle("hidden", !tooManyCards());
  // The drafter by name (catalog.js, DRAFTING): Qwen4-35B-A3B and the Coder; hidden for every other version.
  const drafting = select("drafting", cfg.drafting || "", [["", "Strata's choice"]]);
  const draftingExplain = el("i");
  const draftingField = explained("Drafter", drafting, draftingExplain);
  const node = card({ num: 2, title: "Run", hint: "context and engine" }, requestsWarn, el("div", { class: "fields" },
    field("Context", context, ctxExplain),
    explained("KV format", kv, kvExplain),
    explained("Pictures (vision)", vision, visionExplain),
    explained(mtpLabel, mtp, mtpExplain),
    draftingField,
    explained("Parallel requests", parallel, parallelExplain),
    ...familyFields(cfg, true, ctx.familyControls)));
  let draftingWanted = cfg.drafting || "";  // kept while the list changes with the version (sync)

  /** The longest context the model offers under the field; yellow above it (Strata only warns), red when wrong. */
  function updateContextInfo() {
    const limit = ctx.model.contextLimit();
    if (!limit) ctxExplain.textContent = CONTEXT_HINT;
    else if (limit.from === "file") ctxExplain.textContent = `the model was trained for ${short(limit.tokens)} (${limit.tokens.toLocaleString("en")} tokens), says its file`;
    else ctxExplain.textContent = `Strata offers up to ${short(limit.tokens)} for this model${limit.installed ? "" : " (not downloaded yet)"}`;
    const over = limit && !context.classList.contains("invalid") && contextTokens(context.value) > limit.tokens;
    context.classList.toggle("warn-field", Boolean(over));
    if (over) context.title = limit.from === "file"
      ? "More than the model was trained for: allowed, but answers can get less reliable."
      : "More than Strata offers for this model.";
    else if (!context.classList.contains("invalid")) context.removeAttribute("title");
  }

  /** The fields as the chosen version's engine allows them; runs when the version changes (form.js, sync). */
  function sync(engine, row) {
    // KV format: the engine's own list (kvChoices); a value it does not have becomes its default.
    const kvList = engine.kv(backend());
    const list = kvList || FLASH_KV;
    kv.replaceChildren(...list.map(([v, t]) => el("option", { value: v }, t)));
    if (savedEngine === null) savedEngine = engine.id;
    const kvWanted = kvPicked !== null ? kvPicked : ctx.entry && savedEngine === engine.id ? cfg.kv : null;
    kv.value = list.some(([v]) => v === kvWanted) ? kvWanted : list[0][0];
    kv.disabled = !kvList;
    kvExplain.textContent = engine.kvHint(backend());
    // Pictures: the native engines read them with their own reader, so only on or off; Ling, NemoChonk and Muse-Glimmer
    // let the person put the reader on the card or the CPU (engine.readerChoice).
    const onOff = engine.native && !engine.readerChoice;
    for (const o of vision.options) if (o.value === "gpu" || o.value === "cpu") o.disabled = onOff;
    if (onOff && (vision.value === "gpu" || vision.value === "cpu")) vision.value = "on";
    visionExplain.textContent = engine.pictureHint(row);
    syncDrafter(engine, row);
    const top = maxParallel(row);
    parallel.max = top;
    parallelExplain.textContent = top === 1 ? "this model answers one request at a time" : engine.parallelHint(top);
    ctx.checks.check(parallel);
    // The contexts Strata offers for this model (Hy4-Flash up to 128K, Inkling-2-Mini up to 256K).
    const offered = row && Array.isArray(row.contexts) && row.contexts.length ? row.contexts : cat.contexts;
    if (offered.length) contexts.replaceChildren(...offered.map((t) => el("option", { value: contextText(t) })));
  }

  // The drafter: Strata's default, on or off (catalog.js, ENGINES: draft layer, the native drafters, the MTP file).
  function syncDrafter(engine, row) {
    const d = engine.drafter;
    mtpLabel.textContent = d.label;
    const text = { "": drafterText(d.auto, row), on: "on", off: d.off };
    for (const o of mtp.options) { o.textContent = text[o.value]; if (o.value === "on") o.hidden = o.disabled = !d.canTurnOn; }
    if (!d.canTurnOn && mtp.value === "on") mtp.value = "";
    mtpExplain.textContent = drafterText(d.hint, row);
    syncDrafting(engine, row);
  }

  // The drafter by name: the version's own list (Qwen4, Coder). Qwen4's DFlash2 (Strata 0.2.29) only where Strata
  // offers it (probe field dflash2, from the installed engine and the card); Strata's own line why not, or that it was
  // slower on this card (dflash2_note, dflash2_hint, 0.2.33), is shown as it is. A saved choice stays selected, with a
  // note, so nothing changes behind the user's back.
  function syncDrafting(engine, row) {
    const own = draftingOf(row);
    draftingField.classList.toggle("hidden", !own);
    if (!own) return;
    if (drafting.dataset.family !== row.family) {
      drafting.dataset.family = row.family;
      drafting.replaceChildren(...own.choices.map(([v, t]) => el("option", { value: v }, t)));
      drafting.value = own.choices.some(([v]) => v === draftingWanted) ? draftingWanted : "";
    }
    const no = engine.id === "qwen4" && row.dflash2 === false;
    for (const o of drafting.options) if (o.value === "dflash2") o.disabled = no && drafting.value !== "dflash2";
    // the Coder's draft layer off: no drafter to choose (model_config refuses the two together)
    const layerOff = (engine.id === "flash" || engine.id === "hy41") && mtp.value === "off";
    for (const o of drafting.options) if (o.value) o.disabled = o.disabled || (layerOff && drafting.value !== o.value);
    draftingExplain.textContent = layerOff ? engine.id === "hy41" ? "drafting is off, so there is no drafter to choose" : "the draft layer is off, so there is no drafter to choose"
      : !no ? (engine.id === "qwen4" && row.dflash2_hint ? `${DFLASH2_HINT}. ${row.dflash2_hint}` : own.hint || DFLASH2_HINT)
        : drafting.value === "dflash2"
          ? `${row.dflash2_note || "Strata does not offer DFlash2 for this build on this card."} Choose Strata's choice.`
          : row.dflash2_note || "Strata does not offer DFlash2 for this build on this card.";
  }

  return {
    node, contexts, updateRequestsWarn, fields: { context, kv, vision, mtp, parallel, drafting },
    sync, updateContextInfo,
    context: () => context.value.trim(),
    values: (engine) => ({
      context: context.value.trim(), kv: kv.value,
      vision: engine.native && !engine.readerChoice && (vision.value === "gpu" || vision.value === "cpu") ? "on" : vision.value,
      mtp: !engine.drafter.canTurnOn && mtp.value === "on" ? "" : mtp.value,
      drafting: draftingOf(ctx.row) ? drafting.value : "",
      parallel: Number(parallel.value || 0),
    }),
    rules: () => [
      [context, (v) => CONTEXT_RE.test(v) ? "" : "A context size such as 32k, 128k, 1m or a number of tokens."],
      [parallel, (v) => {
        const top = maxParallel(ctx.row);
        if (tooManyCards()) {
          return "0 or 1 with several cards: this model takes several requests at once on one card only. Choose one card in section 3.";
        }
        if (ctx.tensorParallel() && Number(v) > 1) return "0 or 1 with tensor parallelism: the two cards then work on one request together.";
        return v === "" || whole(v, 0, top) ? "" : top === 1 ? "0 or 1: this model answers one request at a time." : `0 (${parallelDefault(ctx.row)}) or 1 to ${top}.`;
      }],
    ],
    wire() {
      context.addEventListener("input", updateContextInfo);
      // a new choice changes the note and whether DFlash2 can be chosen again; sync() would skip it (same engine)
      drafting.addEventListener("change", () => { draftingWanted = drafting.value; syncDrafting(ctx.engine, ctx.row); });
      mtp.addEventListener("change", () => syncDrafting(ctx.engine, ctx.row));
      kv.addEventListener("input", () => { kvPicked = kv.value; });
      parallel.addEventListener("input", () => updateRequestsWarn());
    },
    /** The fields whose change moves the estimate (the KV cache per session; the draft layer takes VRAM too). */
    estimateInputs: [context, kv, parallel, mtp],
  };
}
