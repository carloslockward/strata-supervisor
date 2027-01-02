// How the pages are set: "My groups" or "By model", and what is folded (user, 2027-01-02). Kept on the server
// (page-views.toml, web/settings.py), so every browser starts the same way; the theme and the sidebar's width stay in the
// browser. Read when the page loads and when its tab comes to the front again, not at every poll: a fold on one device
// must not move the list under the hand on another.
import { api } from "./api.js";
import { redraw } from "./state.js";

const SECTION = "page-views";
// web/settings.py, FILES; used until the server has answered
let views = {
  configs: { view: "groups", folded: [], ungrouped_folded: true },
  models: { folded: [] },
  hardware: { folded: [] },
  sidebar: { configs_folded: false },
};
let saving = Promise.resolve();
let waiting = 0;     // saves on their way: what the server says meanwhile is older than what is shown
let onchange = () => {};

/** `fn` runs after the views were read (main.js: the sidebar is not drawn by the pages). */
export const onViews = (fn) => { onchange = fn; };
export const viewOf = (table) => views[table];
export const foldedIn = (table) => new Set(views[table].folded);

/** Change some values of a table, here at once and on the server; the others there stay. */
export function setView(table, changes) {
  views[table] = { ...views[table], ...changes };
  waiting += 1;
  saving = saving.then(() => api("/api/settings", { [SECTION]: { [table]: changes } }))
    .catch((e) => console.error(e))   // it still holds in this tab; the server logs why, and the Settings page shows a broken file
    .finally(() => { waiting -= 1; });
}
export const setFolded = (table, folded) => setView(table, { folded: [...folded] });

export async function loadViews() {
  let read;
  try { read = (await api("/api/settings")).settings[SECTION]; } catch (e) { return; }   // tick() reports it
  if (waiting) return;
  const before = JSON.stringify(views);
  views = read;
  takeOver();
  if (JSON.stringify(views) === before) return;
  onchange();
  redraw();
}

document.addEventListener("visibilitychange", () => { if (!document.hidden) loadViews(); });

// Until v1.2.2 each browser kept this for itself: the first one that comes with something of its own brings it along, as
// long as nothing is saved on the server. Goes out together with the entries of that version in migrations.py.
const OLD_KEYS = ["dashboard-view", "dashboard-folded", "dashboard-ungrouped-open", "models-folded", "hardware-folded", "configs-folded"];
// "other:" and "invalid:" had a control character in front
const asList = (text) => { try { const l = JSON.parse(text || "[]"); return Array.isArray(l) ? l.map((k) => String(k).replace(/^\u0000(.*)$/, "$1:")) : []; } catch (e) { return []; } };
function takeOver() {
  let old;
  try {
    old = Object.fromEntries(OLD_KEYS.map((k) => [k, localStorage.getItem(k)]));
    OLD_KEYS.forEach((k) => localStorage.removeItem(k));
  } catch (e) { return; }   // private mode
  const untouched = views.configs.view === "groups" && views.configs.ungrouped_folded && !views.sidebar.configs_folded
    && ["configs", "models", "hardware"].every((t) => !views[t].folded.length);
  if (!untouched || !Object.values(old).some(Boolean)) return;
  setView("configs", { view: old["dashboard-view"] === "model" ? "model" : "groups", folded: asList(old["dashboard-folded"]),
    ungrouped_folded: old["dashboard-ungrouped-open"] !== "1" });
  setFolded("models", asList(old["models-folded"]));
  setFolded("hardware", asList(old["hardware-folded"]));
  setView("sidebar", { configs_folded: old["configs-folded"] === "1" });
}
