// The settings form (edit and new), DESIGN.md sections 1 to 4. Each section is a module of its own (model, run, cards,
// memory, advanced); this one joins them: the shared context, the sync when the version changes, Save and Plan.
//
// ctx, shared by the sections:
//   cfg, entry, name, cat   the saved settings (with defaults), its /api/models entry, its name, Strata's catalog
//   row, engine             the chosen version's catalog row and engine kind (catalog.js, ENGINES), set by sync()
//   familyControls          engine kind -> family option name -> its input (fields.js, familyFields)
//   model, run, cards, memory, advanced, checks   the sections
//   sync(), formConfig()    below
import { state, backend } from "../state.js";
import { api, refreshModels } from "../api.js";
import { el, go, cardHead } from "../dom.js";
import { DEFAULTS, EFFORT_HINT, ENGINES, FAMILY_OPTIONS, PLE_BF16_HINT, PLE_HINT, configEntry, engineOf } from "../catalog.js";
import { defaultRoles } from "../estimate.js";
import { renderPlan } from "../plan-view.js";
import { deleteConfig, setCrumb, showView } from "../shell.js";
import { modelSection } from "./model.js";
import { runSection } from "./run.js";
import { cardsSection } from "./cards.js";
import { memorySection } from "./memory.js";
import { advancedSection } from "./advanced.js";
import { formChecks } from "./checks.js";

const takesEngram = (row) => Boolean(row && row.hy41 && row.option_files && row.option_files.iq4_nl);

export function settingsForm(body, name, entry) {
  const status = state.status;
  const cfg = { ...DEFAULTS, ...((entry && entry.config) || {}) };
  if (!entry && status && status.gpus.length) cfg.gpu_roles = defaultRoles();
  const ctx = {
    cfg, entry, name,
    cat: state.models ? state.models.catalog : { rows: [], contexts: [], error: null },
    row: null, engine: ENGINES.flash, familyControls: {},
  };
  /** Is tensor parallelism chosen for this version (an option of three families, NVIDIA only)? */
  const tpControl = () => backend() === "cuda" && (ctx.familyControls[ctx.engine.id] || {}).tp;
  ctx.tensorParallel = () => Boolean(tpControl()) && tpControl().value === "on";
  let syncedKey = null;  // what sync() last set the form up for

  ctx.model = modelSection(ctx);
  ctx.run = runSection(ctx);
  ctx.cards = cardsSection(ctx);
  ctx.memory = memorySection(ctx);
  ctx.advanced = advancedSection(ctx);

  const planBox = el("div", { class: "col-8" });
  const planCard = el("section", { class: "card hidden" }, cardHead({ title: "Plan", hint: "what loading these settings would need" }),
    el("div", { class: "card-body" }, planBox));
  const err = el("span", { class: "error-text" });
  const planBtn = el("button", { type: "button", class: "big", onclick: plan }, "Plan");
  const loaded = entry && status && status.model.active === name;
  const form = el("form", { autocomplete: "off", novalidate: true },
    loaded ? el("div", { class: "banner note" }, "This model is loaded. Saved changes apply at its next load.") : null,
    ctx.model.node, ctx.run.node, ctx.cards.node, ctx.memory.node, ctx.advanced.node, planCard,
    el("div", { class: "actionbar" }, el("button", { type: "submit", class: "primary big" }, "Save"), planBtn, err,
      el("span", { class: "hint" }, entry ? "Saved changes apply at the next load." : "Nothing is loaded until you press Load on the model page.")),
    ctx.run.contexts);
  body.append(form);
  if (entry) {
    body.append(el("div", { class: "danger-zone" }, el("div", { class: "grow" }, el("strong", {}, "Delete this config"),
      el("div", { class: "hint" }, "Removes the settings, the logs and the files Strata keeps for this config. The downloaded model files stay.")),
      el("button", { class: "danger", disabled: status && status.model.active === name, onclick: () => deleteConfig(name) }, "Delete")));
  }
  ctx.checks = formChecks(ctx, err);

  /**
   * The chosen version decides what the form offers (catalog.js, ENGINES): Qwen3.6 and the native families have no
   * RAM modes or VRAM reserve, some engines no KV format, their own drafter, parallel limit and cards. Runs when the
   * version changes; does nothing while the engine and the build's own figures stay the same.
   */
  ctx.sync = () => {
    const row = ctx.model.row();
    const engine = engineOf(row);
    // Qwen4-35B-A3B: pictures, parallel requests and PLE tables differ per build (catalog row, Strata 0.2.28 and
    // 0.2.32), and the Coder has a drafter list of its own (0.2.32), so they are part of the key; so is whether DFlash2
    // can be chosen and Strata's line about it (0.2.33), which can differ between builds.
    const key = `${engine.id}|${row && row.family}|${row && row.reads_pictures}|${row && row.parallel_max}|${row && (row.ple_choices || []).join(",")}`
      + `|${row && row.dflash2}|${row && row.dflash2_note}|${row && row.dflash2_hint}`
      + `|${row && (row.effort_levels || []).join(",")}|${takesEngram(row)}`;
    if (key === syncedKey) return;
    syncedKey = key;
    ctx.row = row;
    ctx.engine = engine;
    ctx.run.sync(engine, row);
    ctx.memory.sync(engine);
    // The family's own options: only those of the chosen family are shown and sent (formConfig).
    for (const node of form.querySelectorAll("[data-family-kind]")) node.classList.toggle("hidden", node.dataset.familyKind !== engine.id);
    for (const o of (FAMILY_OPTIONS[engine.id] || []).filter((x) => x.cudaOnly && backend() !== "cuda")) {
      ctx.familyControls[engine.id][o.name].closest("label").classList.add("hidden");
    }
    syncPle(row);
    syncEffort(row);
    syncEngram(row);
    ctx.cards.sync();
  };

  /**
   * Qwen4's PLE table: only the tables the chosen build takes (probe field ple_choices: q4/q8 for the .strata builds,
   * default/bf16 for the GGUF builds with the choice, Strata 0.2.32); hidden for a build without any. A saved value the
   * build does not take stays selected with a note.
   */
  function syncPle(row) {
    const ple = (ctx.familyControls.qwen4 || {}).ple;
    if (!ple || ctx.engine.id !== "qwen4") return;
    const allowed = (row && row.ple_choices) || [];
    for (const o of ple.options) if (o.value) o.hidden = o.disabled = !allowed.includes(o.value) && o.value !== ple.value;
    const label = ple.closest("label");
    label.classList.toggle("hidden", !allowed.length && !ple.value);
    label.querySelector("i").textContent = ple.value && !allowed.includes(ple.value)
      ? "this build does not take that table; choose Strata's choice"
      : allowed.includes("bf16") ? PLE_BF16_HINT : PLE_HINT;
  }

  /**
   * Hy4.1-Flash's thinking effort: only the levels the chosen build knows (probe field effort_levels, Strata 0.2.45). A
   * saved level it does not know stays selected with a note.
   */
  function syncEffort(row) {
    const effort = (ctx.familyControls.hy41 || {}).effort;
    const levels = row && row.effort_levels;
    if (!effort || ctx.engine.id !== "hy41") return;
    const known = (v) => !levels || !levels.length || levels.includes(v);
    for (const o of effort.options) if (o.value) o.hidden = o.disabled = !known(o.value) && o.value !== effort.value;
    effort.closest("label").querySelector("i").textContent = effort.value && !known(effort.value)
      ? "this build knows only off and high; Strata takes high" : EFFORT_HINT;
  }

  /** Hy4.1-Flash's Engram table: a choice of the GSQ-RCO builds only (Strata 0.2.47); emptied and hidden for the others. */
  function syncEngram(row) {
    const engram = (ctx.familyControls.hy41 || {}).hy4_engram;
    if (!engram || ctx.engine.id !== "hy41") return;
    engram.closest("label").classList.toggle("hidden", !takesEngram(row));
    if (!takesEngram(row)) engram.value = "";
  }

  /** The settings as the form shows them now, as /api/models/<name> takes them. */
  ctx.formConfig = () => ({
    ...ctx.model.values(),
    ...ctx.run.values(ctx.engine),
    ...ctx.cards.values(),
    ...ctx.memory.values(ctx.engine),
    ...ctx.advanced.values(),
    // every family option empty, then those of the chosen family (model_config refuses the others' values); an
    // option two families share (effort) takes the chosen family's field
    ...Object.fromEntries(Object.values(FAMILY_OPTIONS).flat().map((o) => [o.name, o.number ? 0 : ""])),
    ...Object.fromEntries((FAMILY_OPTIONS[ctx.engine.id] || []).map((o) => {
      const raw = ctx.familyControls[ctx.engine.id][o.name].value.trim();
      return [o.name, o.number ? Number(raw || 0) : raw];
    })),
  });

  /** All checks, then the name and the settings. */
  function checked() {
    const c = ctx.formConfig();
    ctx.checks.checkAll(c);
    return [ctx.model.targetName(), c];
  }

  async function save(event) {
    event.preventDefault();
    try {
      const [target, c] = checked();
      const renamed = Boolean(entry) && target !== name;
      if ((!entry || renamed) && configEntry(target)) {
        throw Object.assign(new Error(`Settings named ${target} already exist.`), { field: ctx.model.fields.nameInput });
      }
      if (renamed) await api(`/api/models/${name}/rename`, { to: target, config: c });
      else await api(`/api/models/${target}`, c);
      err.textContent = "";
      await refreshModels();
      go(`#/configs/${target}`);
    } catch (e) { ctx.checks.showError(e); }
  }

  async function plan() {
    planBtn.disabled = true;
    try {
      const [target, c] = checked();
      err.textContent = "";
      planCard.classList.remove("hidden");
      planBox.replaceChildren(el("span", { class: "muted" }, "Asking Strata…"));
      renderPlan(planBox, await api(`/api/models/${target}/plan`, { config: c }));
      planCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (e) { ctx.checks.showError(e); }
    finally { planBtn.disabled = false; }
  }

  // Listeners: the checks first, so a field is marked before the code that reads the mark runs (run.js, context).
  ctx.checks.wire();
  form.addEventListener("submit", save);
  ctx.model.wire();
  ctx.run.wire();
  const pleControl = (ctx.familyControls.qwen4 || {}).ple;
  if (pleControl) pleControl.addEventListener("change", () => syncPle(ctx.row));
  ctx.familyControls.hy41.effort.addEventListener("change", () => syncEffort(ctx.row));
  for (const controls of Object.values(ctx.familyControls)) {
    if (controls.tp) controls.tp.addEventListener("change", () => { ctx.cards.render(); ctx.checks.check(ctx.run.fields.parallel); });
  }
  ctx.memory.wire();
  form.addEventListener("change", () => ctx.model.renderChosen());   // the download size follows every choice (pictures, drafter, tables)
  for (const n of ctx.run.estimateInputs) n.addEventListener("input", ctx.memory.updateEstimates);
  ctx.model.start();
  ctx.model.renderSource();
  ctx.memory.renderRam(cfg.ram_mode);
  ctx.cards.render();
  ctx.model.openPicker();
  // Whether something in the form is not saved yet: the "TOML View" switch asks before it drops the form.
  const values = () => JSON.stringify([ctx.model.fields.nameInput.value, ctx.formConfig()]);
  const before = values();
  return { dirty: () => values() !== before };
}

export function newConfigPage() {
  setCrumb({ text: "Model configs", href: "#/configs" }, { text: "New config" });
  const body = el("div", { class: "stack" });
  showView(body);
  settingsForm(body, "", null);
  return null;
}
