// Settings form, section 1 "Model": a prepared Strata model from the picker, or a folder of own GGUF files that
// Strata recognises. Name, family and version (DESIGN.md, section 1).
import { state } from "../state.js";
import { api } from "../api.js";
import { el, go, badge, card, chips, field } from "../dom.js";
import { NAME_PATTERN, STRATA_MODELS_DIR, VERSION_LABELS, catalogGroups, catalogRow, downloadGb, readsPictures, rowTitle,
  suggestName, versionLabel } from "../catalog.js";
import { fitOf } from "../estimate.js";
import { offeredBadge } from "../model-state.js";
import { input } from "./fields.js";

// Strata 0.2.23: a version it no longer offers is listed only while installed (offered false); it keeps running but
// cannot be downloaded again. "update" marks an installed file older than the one Strata has now (Inkling-2-Mini:
// the 0.2.22 SQ-20 or picture reader, inkling_family.has_newer_file), also on a version no longer offered.
const OLD_VERSION_TEXT = "Strata Supervisor info: Strata no longer offers this version. The files on disk keep working, "
  + "but they cannot be downloaded again.";
// A version Strata still lists but its launch refuses (catalog.py `loadable`; old Inkling-2-Mini builds in Strata 0.2.29)
const NOT_LOADABLE_TEXT = "Strata Supervisor info: Strata no longer offers this version and its launch refuses it, "
  + "although the files are on disk. Pick another version.";
const oldText = (r) => (r.loadable === false ? NOT_LOADABLE_TEXT : OLD_VERSION_TEXT);
// Hy4-Flash's GGUF builds (catalog.py manual_download): `strata launch` refuses to download them.
const MANUAL_TEXT = "Strata Supervisor info: Strata's launch cannot download this version. Download its files by hand into "
  + "a folder under /models and choose that folder under \"GGUF file\".";
const UPDATE_TEXT = "Strata Supervisor info: Strata has a newer file for this version (the model file or the picture "
  + "reader). The file on disk keeps working. Get the newer one on the Models page.";
// Qwen4-35B-A3B on strata-q4-lite that Strata now runs on its main engine (catalog.py route_move, Strata 0.2.33, AMD).
const MOVE_TEXT = "Strata Supervisor info: Strata can prepare this version once for its faster main engine. Strata's "
  + "launch does not do it; start it on the Models page.";
// A newer file first: the move works on that one (web/api.py _mark_updates).
const moves = (r) => Boolean(r.route_move && !r.update);
const FIT_BADGE = { ok: "ok", slow: "warn", no: "bad" };

export function modelSection(ctx) {
  const { cfg, cat, entry, name } = ctx;
  let source = cfg.model_path ? "gguf" : "prepared";
  let ownModels = null;  // /api/own-models
  let autoName = "";     // the last suggested name; replaced on the next pick as long as nobody typed over it

  const nameInput = input({ name: "config_name", class: "mono", required: true, pattern: NAME_PATTERN.source.slice(1, -1),
    maxlength: 48, value: name || "", readonly: Boolean(entry) });
  // Family and version are Strata's own names (`--family`, `--model`): lists from Strata's catalog, text fields only
  // when the catalog could not be read. A value the catalog does not know (an older settings file) stays selectable.
  const useLists = cat.rows.length > 0;
  const familyInput = useLists ? el("select", { name: "family", class: "mono" })
    : input({ name: "family", class: "mono", placeholder: "e.g. qwen", value: cfg.family });
  const modelInput = useLists ? el("select", { name: "model", class: "mono" })
    : input({ name: "model", class: "mono", placeholder: "e.g. Q2_0", value: cfg.model });
  // The folder of own GGUF files: a list of the folders in /models, like the other lists.
  const pathInput = el("select", { name: "model_path", class: "mono" });
  const sourceTabs = el("div");
  const chosen = el("div", { class: "chosen" });
  const picker = el("div", { class: "picker hidden" });
  const folderNote = el("span", { class: "chosen" });   // Strata's answer for the chosen folder (pickFolder)
  const folderField = el("label", { class: "f" }, el("b", {}, "Folder"), pathInput,
    el("i", {}, "a folder in /models with the .gguf files of one model; Strata says which model it is"), folderNote);
  const versionExplain = el("i");
  const preparedBox = el("div", { class: "col-12" }, chosen, picker);
  const node = card({ num: 1, title: "Model", hint: "what to run" }, sourceTabs, preparedBox,
    el("div", { class: "fields" },
      field("Name", nameInput, entry ? "fixed once saved" : "lowercase, used for Strata's preset"),
      folderField,
      field("Family", familyInput, "Strata's model family; empty only when the version is unique"),
      el("label", { class: "f" }, el("b", {}, "Version"), modelInput, versionExplain)),
    cat.error ? el("div", { class: "banner note" }, cat.error) : null);

  /** The catalog row of the chosen family and version, or null. */
  const row = () => catalogRow({ model: modelInput.value.trim(), family: familyInput.value.trim() });
  const pickerOpen = () => !picker.classList.contains("hidden");

  function renderSource() {
    sourceTabs.replaceChildren(chips([["prepared", "Prepared Strata model"], ["gguf", "GGUF file"]], source, (id) => { source = id; renderSource(); }));
    preparedBox.classList.toggle("hidden", source !== "prepared");
    folderField.classList.toggle("hidden", source !== "gguf");
    versionExplain.textContent = source === "gguf"
      ? "which of Strata's versions these files are; Strata needs it for its prepared data"
      : "Strata's name for the version, e.g. Q2_0, IQ3_S, Gyro-S";
    renderChosen();
    if (source === "gguf" && !ownModels) loadOwnModels();
  }

  // ---- family and version lists

  function fillFamilies(selected) {
    if (!useLists) return;
    const fams = new Map();
    for (const r of cat.rows) if (r.family && !fams.has(r.family)) fams.set(r.family, r.family_title || r.family);
    const opts = [["", "— Strata's choice —"], ...[...fams].map(([id, title]) => [id, `${id} · ${title}`])];
    if (selected && !fams.has(selected)) opts.push([selected, `${selected} (not in Strata's list)`]);
    familyInput.replaceChildren(...opts.map(([v, t]) => el("option", { value: v, selected: v === selected }, t)));
  }

  function fillVersions(selected) {
    if (!useLists) return;
    const fam = familyInput.value;
    const seen = new Set();
    const rows = cat.rows.filter((r) => (!fam || r.family === fam) && !seen.has(r.model) && seen.add(r.model));
    const opts = [["", "— choose —"], ...rows.map((r) => {
      const label = VERSION_LABELS[r.model];
      return [r.model, label && label !== r.model ? `${r.model} · ${label}` : r.model];
    })];
    if (selected && !rows.some((r) => r.model === selected)) opts.push([selected, `${selected} (not in Strata's list${fam ? " for " + fam : ""})`]);
    modelInput.replaceChildren(...opts.map(([v, t]) => el("option", { value: v, selected: v === selected }, t)));
  }

  function setModel(family, model) {
    if (useLists) { fillFamilies(family); familyInput.value = family; fillVersions(model); }
    else familyInput.value = family;
    modelInput.value = model;
  }

  /** A new config takes a suggested name until somebody types one. */
  function suggest(text) {
    if (entry || (nameInput.value && nameInput.value !== autoName)) return;
    autoName = text;
    nameInput.value = autoName;
  }

  // ---- own GGUF folders under /models (DESIGN.md, section 1: chosen from a list, no free path)

  async function loadOwnModels() {
    fillFolders("loading");
    try { ownModels = await api("/api/own-models"); } catch (e) { ownModels = { error: e.message, folders: [] }; }
    fillFolders();
    ctx.run.updateContextInfo();
  }

  const chosenFolder = () => ((ownModels && ownModels.folders) || []).find((fo) => fo.path === pathInput.value);

  /**
   * The longest context the model offers, shown under the Context field. The model file's header is the truth
   * (own GGUF folders, and Strata models already downloaded); for a model not downloaded yet, Strata's catalog.
   */
  function contextLimit() {
    if (source === "gguf") {
      const folder = chosenFolder();
      const n = folder && folder.header && folder.header.context_length;
      return typeof n === "number" ? { tokens: n, from: "file" } : null;
    }
    const r = row();
    if (r && typeof r.trained_context === "number") return { tokens: r.trained_context, from: "file" };
    if (r && typeof r.max_context === "number") return { tokens: r.max_context, from: "catalog", installed: Boolean(r.installed) };
    return null;
  }

  /** The folder list. A folder that cannot be used stays visible but cannot be chosen; the reason is in its text. */
  function fillFolders(loading) {
    const current = pathInput.value || cfg.model_path || "";
    const om = ownModels || { folders: [] };
    const opts = [];
    if (loading === "loading") {
      opts.push(current ? [current, current, false] : ["", "loading…", true]);
      pathInput.replaceChildren(...opts.map(([v, t, off]) => el("option", { value: v, disabled: off, selected: true }, t)));
      return;
    }
    if (om.error) opts.push(["", `— ${om.error} —`, true]);
    else if (!om.exists) opts.push(["", "— nothing is mounted at /models —", true]);
    else if (!om.folders.length && !(om.broken || []).length) opts.push(["", "— no folders in /models —", true]);
    else opts.push(["", "— choose —", false]);
    for (const fo of om.folders || []) {
      const problem = fo.error ? "no usable .gguf files" : fo.missing.length ? `shards missing: ${fo.missing.join(", ")}` : "";
      opts.push([fo.path, problem ? `${fo.name} (${problem})` : fo.name, Boolean(problem)]);
    }
    for (const b of om.broken || []) opts.push(["", `${b.name} (a link that leads nowhere in the container)`, true]);
    for (const loose of om.loose_files || []) opts.push(["", `${loose} (a file, not a folder)`, true]);
    if (current && !(om.folders || []).some((fo) => fo.path === current)) opts.push([current, `${current} (not in /models)`, false]);
    pathInput.replaceChildren(...opts.map(([v, t, off]) => el("option", { value: v, disabled: off, selected: v === current && v !== "" }, t)));
  }

  /**
   * A folder was chosen: Strata says which of its models the files are (POST /api/own-models/identify), and family
   * and version follow its answer. Nothing is guessed here: when Strata does not take the folder, its own words are
   * shown and family and version stay empty for a choice by hand.
   */
  async function pickFolder() {
    const path = pathInput.value;
    const folder = chosenFolder();
    if (!folder) { folderNote.replaceChildren(); return; }
    folderNote.replaceChildren(el("span", { class: "hint" }, "Asking Strata which model these files are…"));
    let answer;
    try { answer = await api("/api/own-models/identify", { path }); } catch (e) { answer = { ok: false, failed: e.message }; }
    if (pathInput.value !== path) return;   // another folder was chosen meanwhile
    if (answer.ok) {
      setModel(answer.family || "", answer.model);
      folderNote.replaceChildren(badge("recognised", "ok"), el("span", { class: "hint" }, "Strata: ", answer.title || `${answer.family} ${answer.model}`));
    } else {
      setModel("", "");
      folderNote.replaceChildren(badge("not recognised", "bad"), el("span", { class: "hint" },
        answer.failed ? answer.failed : answer.message || "Strata error: no answer."));
    }
    const r = row();
    const fromFolder = folder.name.toLowerCase().replace(/[^a-z0-9_-]+/g, "_").replace(/^[^a-z]+/, "");
    const text = r ? suggestName(r, ctx.run.context()) : fromFolder;
    suggest(NAME_PATTERN.test(text) ? text : "");
    renderChosen();
    ctx.memory.updateEstimates();
  }

  // ---- the chosen model and the picker

  function renderChosen() {
    ctx.run.updateContextInfo();
    ctx.sync();
    const r = row();
    const toggle = el("button", { type: "button", onclick: () => { picker.classList.toggle("hidden"); renderPicker(); } },
      pickerOpen() ? "Close list" : (r ? "Change" : "Choose a model"));
    if (!cat.rows.length) { chosen.replaceChildren(el("span", { class: "hint" }, "Strata's model list is not available. Type family and version below.")); return; }
    if (!r) {
      chosen.replaceChildren(...[toggle, modelInput.value.trim() ? el("span", { class: "hint" }, "Not in Strata's list. Check family and version below.") : null]
        .filter(Boolean));
      return;
    }
    chosen.replaceChildren(toggle, el("b", {}, rowTitle(r)), el("span", { class: "mono muted" }, `${r.family} ${r.model}`), ...locationInfo(r));
  }

  function lifecycleBadges(r) {
    // "update available" leads to the Models page, where the old file has the update button (DESIGN.md, section 1)
    const toModels = (e) => { e.stopPropagation(); go("#/models"); };
    return [offeredBadge(r, true),
      r.update ? el("a", { href: "#/models", title: UPDATE_TEXT, onclick: toModels }, badge("update available", "acc")) : null,
      moves(r) ? el("a", { href: "#/models", title: MOVE_TEXT, onclick: toModels }, badge("faster engine available", "acc")) : null];
  }

  function locationInfo(r) {
    if (r.installed) {
      return [badge("on disk", "ok"), ...lifecycleBadges(r).filter(Boolean),
        el("span", { class: "hint" }, "in ", el("span", { class: "mono" }, STRATA_MODELS_DIR),
          r.offered === false ? ". " + oldText(r) : "", r.update ? (r.offered === false ? " " : ". ") + UPDATE_TEXT : "",
          moves(r) ? ". " + MOVE_TEXT : "")];
    }
    const dl = downloadGb(r, ctx.formConfig());
    const gb = typeof dl === "number" ? `${dl.toFixed(1)} GB` : "size unknown";
    if (r.manual_download) return [badge("manual download", "warn"), el("span", { class: "hint" }, MANUAL_TEXT)];
    return [badge("download", "acc"), el("span", { class: "hint" }, `downloaded at the first load, ${gb}`)];
  }

  function renderPicker() {
    if (!pickerOpen()) { renderChosen(); return; }
    const current = row();
    const settings = ctx.formConfig();
    const limits = state.status && state.status.limits;
    const legend = limits && limits.ram_bytes ? el("div", { class: "legend" },
      badge("fits", "ok"), "on the cards and in RAM", badge("SSD reads", "warn"), "only with RAM budget or from the model files, slower",
      badge("too big", "bad"), "for this container", el("span", { class: "hint" }, "· with the cards and context chosen below")) : null;
    picker.replaceChildren(...[legend].filter(Boolean), ...catalogGroups().flatMap((g) => [
      el("div", { class: "group" }, g.title),
      ...g.rows.map((r) => pickerItem(r, current, settings, fitOf({ ...settings, model: r.model, family: r.family || "" }))),
    ]));
    renderChosen();
  }

  function pickerItem(r, current, settings, fit) {
    const dl = downloadGb(r, settings);
    return el("div", {
      class: "item" + (r === current ? " on" : "") + (fit ? " fit-" + fit.level : ""), onclick: () => pick(r),
      title: [fit ? fit.text : "", r.offered === false ? oldText(r) : "", r.update ? UPDATE_TEXT : "", moves(r) ? MOVE_TEXT : ""].filter(Boolean).join("\n") || null },
    el("div", { class: "grow" }, el("div", {}, el("b", {}, versionLabel(r)), " ", el("span", { class: "mono muted small" }, `${r.family} ${r.model}`)),
      r.about ? el("div", { class: "about" }, r.about) : null),
    r.experimental ? badge("experimental", "warn") : null,
    readsPictures(r) ? badge("pictures") : null,
    typeof dl === "number" ? badge(`${dl.toFixed(1)} GB`, "plain") : null,
    r.installed ? badge("on disk", "ok") : null,
    !r.installed && r.manual_download ? el("span", { title: MANUAL_TEXT }, badge("manual download", "warn")) : null,
    ...lifecycleBadges(r),
    fit ? badge(fit.label, FIT_BADGE[fit.level]) : null);
  }

  function pick(r) {
    setModel(r.family || "", r.model);
    suggest(suggestName(r, ctx.run.context()));
    picker.classList.add("hidden");
    renderChosen();
    ctx.memory.updateEstimates();
  }

  return {
    node, fields: { nameInput, familyInput, modelInput, pathInput },
    row, contextLimit, renderChosen,
    /** The picker follows the cards and context chosen below (memory.js, updateEstimates). */
    refreshPicker() { if (pickerOpen()) renderPicker(); },
    targetName: () => nameInput.value.trim(),
    values: () => ({ model: modelInput.value.trim(), family: familyInput.value.trim(), model_path: source === "gguf" ? pathInput.value.trim() : "" }),
    rules: () => [
      [nameInput, (v, saving) => !v ? (saving ? "Give the settings a name." : "")
        : NAME_PATTERN.test(v) ? "" : "Only lowercase letters, digits, '-' and '_', starting with a letter (no capitals, no spaces)."],
      [pathInput, (v, saving) => saving && source === "gguf" && !v ? "Choose the folder with your GGUF files." : ""],
      [modelInput, (v, saving) => saving && !v ? (source === "gguf" ? "Choose which of Strata's versions these files are." : "Choose a model.") : ""],
    ],
    wire() {
      nameInput.addEventListener("input", () => { autoName = ""; });
      familyInput.addEventListener("input", () => { if (useLists) fillVersions(modelInput.value); });
      for (const n of [modelInput, familyInput]) n.addEventListener("input", () => { renderChosen(); ctx.memory.updateEstimates(); });
      pathInput.addEventListener("change", pickFolder);
    },
    start() {
      fillFolders("loading");
      fillFamilies(cfg.family);
      fillVersions(cfg.model);
    },
    renderSource,
    /** A new config without a model opens with the picker (DESIGN.md, section 1). */
    openPicker() {
      if (!entry && source === "prepared" && !cfg.model && cat.rows.length) { picker.classList.remove("hidden"); renderPicker(); }
    },
  };
}
