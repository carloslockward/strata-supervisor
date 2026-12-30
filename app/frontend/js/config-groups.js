// The grouped config list, the same on the dashboard and on the Model configs page (user, 2026-12-30): the views
// "My groups" (the person's own groups, the default) and "By model" (user, 2026-12-15), folding, drag and drop, the
// search field. Each page draws its own rows. The groups live on the server, the view and what is folded in this
// browser, so a change on one page shows on the other.
import { state } from "./state.js";
import { api } from "./api.js";
import { el, icon, searchField, textMatches } from "./dom.js";
import { catalogRow, rowTitle, titleOf } from "./catalog.js";

// Kept across the pages, so the other page starts with them instead of waiting for the server.
let groups = null;        // GET /api/dashboard-groups: [{ name, configs }] in their order
let groupsError = null;

/** `box` holds the list on the page, `redraw()` draws it again. Returns load() (read the groups) and build(). */
export function configGroups(box, redraw) {
  let groupKeys = [];       // the groups shown last, for "Collapse all"
  let dragging = null;      // the config being dragged
  // The search field over the list. While it holds something, only the configs whose name or model fits are shown, under their
  // headings: groups without a hit are left out, folded ones show their hits (what is folded stays saved as it was).
  let query = "";

  async function load() {
    try {
      const r = await api("/api/dashboard-groups");
      groups = r.groups; groupsError = r.error;
    } catch (e) { groupsError = e.message; }
    redraw();
  }

  async function saveGroups(next) {
    try { groups = (await api("/api/dashboard-groups", { groups: next })).groups; groupsError = null; } catch (e) { alert(e.message); }
    redraw();
  }

  const VIEW_KEY = "dashboard-view";
  // "My groups" always at first, also before there is a group (user, 2026-12-15); "By model" once chosen in this browser
  function view() {
    if (!groups) return "model";   // the groups are not read yet
    try { return localStorage.getItem(VIEW_KEY) === "model" ? "model" : "groups"; } catch (e) { return "groups"; }
  }
  function setView(v) {
    try { localStorage.setItem(VIEW_KEY, v); } catch (e) { /* private mode */ }
    redraw();
  }

  function newGroup() {
    const name = (prompt("Name of the new group:") || "").trim();
    if (!name) return;
    if (groups && groups.some((g) => g.name.toLowerCase() === name.toLowerCase())) { alert(`There is already a group called "${name}".`); return; }
    try { localStorage.setItem(VIEW_KEY, "groups"); } catch (e) { /* private mode */ }
    saveGroups([...(groups || []), { name, configs: [] }]);
  }

  function renameGroup(old) {
    const name = (prompt(`New name for the group "${old}":`, old) || "").trim();
    if (!name || name === old) return;
    if (groups.some((g) => g.name !== old && g.name.toLowerCase() === name.toLowerCase())) { alert(`There is already a group called "${name}".`); return; }
    const folded = foldedGroups();
    if (folded.delete(`group:${old}`)) { folded.add(`group:${name}`); storeFolded(folded); }
    saveGroups(groups.map((g) => (g.name === old ? { ...g, name } : g)));
  }

  function deleteGroup(name) {
    const g = groups.find((x) => x.name === name);
    const n = g ? g.configs.length : 0;
    if (!confirm(`Delete the group "${name}"?` + (n ? `\n\nIts ${n} config${n === 1 ? "" : "s"} move${n === 1 ? "s" : ""} to "Ungrouped"; no config is deleted.` : ""))) return;
    saveGroups(groups.filter((x) => x.name !== name));
  }

  // Move a config into a group ("" = Ungrouped), at the end of it. Groups stay, also when they become empty.
  function moveTo(config, target) {
    const next = groups.map((g) => ({ ...g, configs: g.configs.filter((c) => c !== config) }));
    const into = next.find((g) => g.name === target);
    if (into) into.configs.push(config);
    saveGroups(next);
  }

  // The fallback to drag and drop (phones, keyboards): a small menu in the row.
  function moveMenu(config) {
    const current = (groups || []).find((g) => g.configs.includes(config));
    const select = el("select", { class: "move-to", title: "Move to another group", onclick: (e) => e.stopPropagation(),
      onchange: (e) => moveTo(config, e.target.value) },
    el("option", { value: "\u0000", disabled: true, selected: true }, "Move to…"),
    ...(groups || []).filter((g) => g !== current).map((g) => el("option", { value: g.name }, g.name)),
    current ? el("option", { value: "" }, "Ungrouped") : null);
    return select;
  }

  function dragSource(node, config) {
    node.draggable = true;
    node.addEventListener("dragstart", (e) => {
      dragging = config;
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", config);
      node.classList.add("dragging");
    });
    node.addEventListener("dragend", () => { dragging = null; node.classList.remove("dragging"); clearDropMarks(); });
  }

  // Every element of a group (heading, rows, the empty line) takes a drop; the whole group is marked while over it.
  function dropTarget(node, target) {
    node.dataset.group = target;
    node.addEventListener("dragover", (e) => {
      if (!dragging) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (!node.classList.contains("drop-here")) {
        clearDropMarks();
        box.querySelectorAll("[data-group]").forEach((n) => { if (n.dataset.group === target) n.classList.add("drop-here"); });
      }
    });
    node.addEventListener("drop", (e) => {
      e.preventDefault();
      const config = dragging;
      dragging = null;
      clearDropMarks();
      const from = groups.find((g) => g.configs.includes(config));
      if (config && (from ? from.name : "") !== target) moveTo(config, target);
    });
    return node;
  }
  const clearDropMarks = () => box.querySelectorAll(".drop-here").forEach((n) => n.classList.remove("drop-here"));

  function headNode(key, isFolded, title, sub, ...actions) {
    const fold = query ? { class: "group-head open static" }
      : { class: "group-head" + (isFolded ? "" : " open"), onclick: () => toggleGroup(key), title: isFolded ? "Show its configs" : "Hide its configs" };
    return el("div", { ...fold,
      "data-key": `head:${key}` },
      el("span", { class: "caret" }, icon("caret")),
      el("div", { class: "grow head-name" }, el("span", {}, title), sub ? el("span", { class: "mono muted" }, sub) : null),
      ...actions);
  }

  // "My groups": each group in its order with its configs (an empty one says how to fill it), then "Ungrouped".
  function ownGroupRows(configs, configRow) {
    const byName = new Map(configs.map((c) => [c.name, c]));
    const placed = new Set(groups.flatMap((g) => g.configs));
    const folded = query ? new Set() : foldedGroups();
    const out = [];
    const section = (key, target, title, list, actions, emptyText) => {
      if (query && !list.length) return;
      const isFolded = folded.has(key);
      groupKeys.push(key);
      out.push(dropTarget(headNode(key, isFolded, title, `(${list.length})`, ...actions), target));
      if (isFolded) return;
      if (!list.length) out.push(dropTarget(el("div", { class: "empty group-empty", "data-key": `empty:${key}` }, emptyText), target));
      for (const c of list) {
        const node = configRow(c, key, moveMenu(c.name));
        dragSource(node, c.name);
        out.push(dropTarget(node, target));
      }
    };
    const act = (name, title, fn) => el("button", { class: "icon", type: "button", title, onclick: (e) => { e.stopPropagation(); fn(); } }, icon(name));
    for (const g of groups) {
      section(`group:${g.name}`, g.name, g.name, g.configs.map((n) => byName.get(n)).filter(Boolean),
        [act("edit", "Rename the group", () => renameGroup(g.name)), act("trash", "Delete the group (its configs stay)", () => deleteGroup(g.name))],
        "No configs in this group. Drag one here or use “Move to…” in its row.");
    }
    section(UNGROUPED, "", "Ungrouped", configs.filter((c) => !placed.has(c.name)), [],
      "Every config is in a group. Drag one here to take it out of its group.");
    return out;
  }

  // "By model": a plain heading per model (its title and `family version`, or the own GGUF folder and its path), its
  // configs below. Groups in the order of their first config (the list is sorted by name); unreadable configs last.
  function modelGroupRows(configs, configRow) {
    const map = new Map();
    for (const c of configs) {
      const cfg = c.config;
      const key = !cfg ? "\u0000invalid" : cfg.model_path ? `own:${cfg.model_path}` : `strata:${cfg.family}/${cfg.model}`;
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(c);
    }
    const order = [...map.entries()].sort(([a], [b]) => (a.startsWith("\u0000") ? 1 : 0) - (b.startsWith("\u0000") ? 1 : 0));
    const folded = query ? new Set() : foldedGroups();
    return order.flatMap(([key, list]) => {
      groupKeys.push(key);
      const cfg = list[0].config;
      let title = "Configs that cannot be read", sub = null;
      if (cfg && cfg.model_path) {
        title = cfg.model_path.split("/").filter(Boolean).pop() || cfg.model_path; sub = cfg.model_path;
      } else if (cfg) {
        const row = catalogRow(cfg);
        title = row ? rowTitle(row) : [cfg.family, cfg.model].filter(Boolean).join(" ");
        sub = row ? `${row.family} ${row.model}` : null;
      }
      return [headNode(key, folded.has(key), title, sub), ...(folded.has(key) ? [] : list.map((c) => configRow(c, key, null)))];
    });
  }

  // Folded groups, kept per browser (user, 2026-12-15; like the sidebar's config list): all unfolded at first.
  // "Ungrouped" is folded at first (user, 2026-12-15); once opened it stays open in this browser
  // (`dashboard-ungrouped-open`), so it is kept apart from the list of folded groups.
  const UNGROUPED = "group:";
  function foldedGroups() {
    let folded;
    try { folded = new Set(JSON.parse(localStorage.getItem("dashboard-folded") || "[]")); } catch (e) { folded = new Set(); }
    folded.delete(UNGROUPED);
    let open = false;
    try { open = localStorage.getItem("dashboard-ungrouped-open") === "1"; } catch (e) { /* private mode */ }
    if (!open) folded.add(UNGROUPED);
    return folded;
  }
  function storeFolded(folded) {
    try {
      localStorage.setItem("dashboard-ungrouped-open", folded.has(UNGROUPED) ? "" : "1");
      localStorage.setItem("dashboard-folded", JSON.stringify([...folded].filter((k) => k !== UNGROUPED)));
    } catch (e) { /* private mode */ }
  }
  function saveFolded(folded) { storeFolded(folded); redraw(); }
  function toggleGroup(key) {
    const folded = foldedGroups();
    if (folded.has(key)) folded.delete(key); else folded.add(key);
    saveFolded(folded);
  }

  /** The parts of the list. `configRow(config, place, moveMenu)` draws one row; `place` must be in its data-key,
   * `moveMenu` is the "Move to…" menu or null. */
  function build(configRow) {
    const configs = state.models ? state.models.configs : [];
    const waiting = !state.models || (!groups && !groupsError);
    const v = view();
    groupKeys = [];
    const shown = configs.filter((c) => textMatches(searchText(c), query));
    const rows = waiting || !shown.length ? [] : v === "groups" ? ownGroupRows(shown, configRow) : modelGroupRows(shown, configRow);
    // fold or unfold every group of the view at once (user, 2026-12-15)
    const foldTools = rows.length && !query ? [link("Collapse all", () => saveFolded(new Set([...foldedGroups(), ...groupKeys]))), dot(),
      link("Expand all", () => saveFolded(new Set([...foldedGroups()].filter((k) => !groupKeys.includes(k)))))] : [];
    // "+ New group" at the very end, on the level of the group headings (user, 2026-12-15: far from the groups, so a
    // slip does not open it), in "My groups" only
    if (rows.length && v === "groups" && !query) {
      rows.push(el("div", { class: "group-head add-group", role: "button", tabindex: "0", title: "Make a group of your own", "data-key": "add-group",
        onclick: newGroup, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); newGroup(); } } },
      el("span", { class: "plus" }, "+"), el("span", {}, "New group")));
    }
    if (!rows.length) {
      rows.push(el("div", { class: "empty" }, waiting ? "Loading…"
        : configs.length ? `No config matches “${query}”.` : "No model configs yet. Use “New config”."));
    }
    // the view switch, always (user, 2026-12-15)
    const groupTools = groups
      ? [link("My groups", () => setView("groups"), v === "groups"), dot(), link("By model", () => setView("model"), v === "model")] : [];
    return {
      rows,
      error: groupsError,
      // the count comes after the field on the page: its width changes while typing
      search: searchField((q) => { query = q; redraw(); }),
      count: el("span", { class: "count" }, query ? `(${shown.length} of ${configs.length})` : `(${configs.length})`),
      // "·" between the links of one kind, "|" between the group links and the fold links (user, 2026-12-15)
      tools: [...groupTools, ...(groupTools.length && foldTools.length ? [el("span", { class: "muted bar-sep" }, "|")] : []), ...foldTools],
    };
  }

  return { load, build };
}

// What the search looks at: the config's name and its model as the rows show it (user, 2026-12-30: "Tencent" must find
// test-hy41-iq2ch, whose row shows that model).
const searchText = ({ name, config }) => [name, ...(config ? [titleOf(config, name), config.family, config.model, config.model_path] : [])]
  .filter(Boolean).join(" ");

const link = (text, fn, on) => el("button", { class: "link" + (on ? " on" : ""), type: "button", onclick: fn }, text);
const dot = () => el("span", { class: "muted" }, " · ");
