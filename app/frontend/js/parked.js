// The parked conversations of Hy4.1-Flash (Strata 0.2.45) and Qwen4-35B-A3B (0.2.47; GET /api/model-files, `parked`, one entry per
// family): what they are and their delete button, for the Models page and the dashboard (user, 2026-12-29).
import { state } from "./state.js";
import { api } from "./api.js";
import { badge, el, icon } from "./dom.js";
import { GIB, gib } from "./units.js";
import { addNote } from "./shell.js";

const TITLES = { "hy4-flash": "Hy4.1-Flash", "qwen4-35b-a3b": "Qwen4-35B-A3B" };
const titleOf = (parked) => TITLES[parked.family] || parked.family;
/** The entry of one family, or null. */
export const parkedOf = (files, family) => ((files && files.parked) || []).find((p) => p.family === family) || null;

// Qwen4: only what Strata 0.2.47 left behind; since 0.2.48 the engine starts without it
const parkedText = (parked) => (parked.family === "qwen4-35b-a3b"
  ? "Strata Supervisor info: Strata 0.2.47 kept earlier Qwen4-35B-A3B conversations here. Since Strata 0.2.48 the model no longer goes on with "
    + "them after a restart, so you can delete them to free the space."
  : `Strata Supervisor info: ${titleOf(parked)} keeps earlier conversations here to go on with them faster, up to 32 GiB. `
  + "Deleting them frees the space; the model then reads a continued conversation again from the start.");

// They start small: MiB below 1 GiB, where the pages' GiB would say 0.0
const size = (bytes) => (bytes < GIB ? `${Math.max(1, Math.round(bytes / 2 ** 20))} MiB` : gib(bytes / GIB));

const badges = (parked) => [badge(`${parked.files} file${parked.files === 1 ? "" : "s"}`, "plain"), badge(size(parked.size_bytes), "plain")];

/** In the row of a Hy4.1-Flash config on the dashboard, below its name and model (user, 2026-12-29). */
export const parkedLines = (parked, after) => el("div", { class: "parked", "data-key": "parked" },
  el("div", { class: "line" }, el("em", {}, "Parked conversations"), ...badges(parked), parkedDelete(parked, after)),
  el("div", { class: "sub mono" }, parked.path),
  el("div", { class: "sub" }, parkedText(parked)));

/** The row on the Models page: what they are, where, how many files and how much space, and the delete button. */
export function parkedRow(parked, after, blocked = "") {
  return el("div", { class: "row static", "data-entry": parked.name, "data-key": `parked:${parked.family}` },
    el("div", { class: "grow" },
      el("div", { class: "title" }, "Parked conversations"),
      el("div", { class: "sub mono" }, parked.path),
      el("div", { class: "sub" }, parkedText(parked))),
    ...badges(parked), parkedDelete(parked, after, blocked));
}

/** The trash button; greyed while a model is loaded (`blocked`: another reason). `after` runs once they are deleted. */
function parkedDelete(parked, after, blocked = "") {
  const m = state.status && state.status.model;
  const why = m && (m.active || m.busy || m.launch_running) ? "Unload the model first." : blocked;
  return el("button", { class: "icon danger", title: why || "Delete the parked conversations", disabled: Boolean(why), onclick: async (e) => {
    e.stopPropagation();   // the dashboard's row opens the config
    if (!confirm(`Delete the parked conversations of ${titleOf(parked)} (${size(parked.size_bytes)})?\n\n${parked.path}\n\nThis cannot be undone.`)) return;
    try {
      const r = await api("/api/model-files/delete", { path: parked.path });
      addNote(`Deleted ${r.deleted}, ${size(r.freed_bytes)} freed.`);
    } catch (err) { alert(err.message); }
    await after();
  } }, icon("trash"));
}
