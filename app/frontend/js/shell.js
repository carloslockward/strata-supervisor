// The frame around every page: sidebar, top bar, banners, breadcrumb, and the offline mark of the tab.
import { state } from "./state.js";
import { api, refreshModels } from "./api.js";
import { $, el, icon, go, banner, patch } from "./dom.js";
import { modelState, stateText, strataDownloads, unloadActive } from "./model-state.js";

// A small icon button at the right end of a sidebar link. It does its own thing instead of following the link.
export function navAction(name, title, action) {
  const node = icon(name);
  node.className = "nav-act";
  node.title = title;
  node.setAttribute("role", "button");
  node.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); action(); });
  return node;
}

const onConfigPage = (name) => location.hash === `#/configs/${name}` || location.hash.startsWith(`#/configs/${name}/`);

export async function deleteConfig(name) {
  if (!confirm(`Delete the config “${name}”?\n\nEverything that belongs to it is deleted too: its logs, and the preset, `
    + "profile and start files Strata keeps for it. This cannot be undone.\n\nThe downloaded model files stay.")) return;
  try {
    await api(`/api/models/${name}/delete`, {});
    await refreshModels();
    if (onConfigPage(name)) go("#/configs");
    else { renderShell(); if (state.view && state.view.update) state.view.update(); }
  } catch (e) { alert(e.message); }
}

export function renderShell() {
  const first = location.hash.slice(2).split("/")[0];
  const route = ["configs", "models", "downloads", "new", "logs", "hardware", "settings"].includes(first) ? first : "dashboard";
  document.querySelectorAll(".nav[data-route]").forEach((a) => a.classList.toggle("active", a.dataset.route === route));
  patch($("model-nav"), ...(state.models ? state.models.configs : []).map((c) =>
    el("a", { class: "nav" + (onConfigPage(c.name) ? " active" : ""), href: `#/configs/${c.name}`, title: c.name, "data-key": c.name },
      el("span", { class: "dot " + modelState(c.name) }), el("span", { class: "name" }, c.name),
      navAction("edit", "Settings", () => go(`#/configs/${c.name}/settings`)),
      navAction("trash", "Delete", () => deleteConfig(c.name)))));
  if (!state.status) return;
  renderDownloadMark();
  renderTopBar();
  renderBanners();
}

// The sidebar's download icon: its arrow is yellow while Strata downloads (the queue, or a normal load) or something
// waits in the queue; at the right end the number of entries (user, 2026-12-30).
function renderDownloadMark() {
  const d = state.status.downloads;
  const count = d.waiting.length + (d.running ? 1 : 0);
  $("nav-downloads").classList.toggle("busy", count > 0 || strataDownloads());
  $("nav-downloads").title = [d.running ? `Downloading ${d.running.label}` : "", d.waiting.length ? `${d.waiting.length} waiting` : "",
    d.paused ? "paused" : ""].filter(Boolean).join(", ");
  $("downloads-count").textContent = count || "";
}

function renderTopBar() {
  const status = state.status;
  const m = status.model;
  const st = m.active ? modelState(m.active) : "stopped";
  // A download or an update may run beside a loaded model; here it shows only while none is loaded.
  const run = status.downloads.running;
  const updating = !m.active && run;
  $("top-dot").className = "dot " + (updating ? "loading" : st);
  $("top-state").className = "badge " + (updating ? "loading" : st);
  $("top-state").textContent = updating ? `${run.kind === "update" ? "updating" : "downloading"} ${run.label}` : m.active ? `${m.active} · ${stateText(st)}` : "no model loaded";
  // Cancel or unload from every page, not only from the model's own page (DESIGN.md, section 3, point 10).
  const label = st === "unloading" || state.pendingUnload ? "Unloading…" : st === "loading" ? "Cancel loading" : "Unload";
  patch($("top-action"), ...(m.active && st !== "stopped" ? [el("button", { class: "danger", title: label,
    disabled: st === "unloading" || state.pendingUnload, onclick: unloadActive }, icon("stop"), label)] : []));
}

function renderBanners() {
  const status = state.status;
  const m = status.model;
  const list = [];
  const add = (kind, text) => list.push(banner(kind, text));
  status.checks.errors.forEach((t) => add("error", t));
  if (status.placeholder.error && !m.active) add("error", status.placeholder.error);
  if (status.gpu_error) add("error", status.gpu_error);
  // Every error text comes tagged from the server: "Strata error:" for Strata's own messages, "Strata Supervisor
  // error:" for the supervisor's (core/messages.py), and is in the log as well.
  if (m.active && m.launch_error) add("error", `${m.launch_error} (${m.active})`);
  if (m.active && m.launch_error && m.launch_note) add("note", m.launch_note);
  // settings Strata left out at this load (launch_notes.py), until the unload
  for (const d of (m.active && m.dropped) || []) {
    list.push(banner("warn parts", el("div", {}, d.strata), el("div", {}, d.note),
      el("a", { href: `#/configs/${m.active}/settings` }, "Open settings")));
  }
  if (m.active && m.error) add("error", `${m.error} (${m.active})`);
  if (status.unload.error) add("error", status.unload.error);
  // a failed download or update, until it is tried again or taken off the Downloads page's list, which shows it itself
  const failed = status.downloads.finished.find((i) => i.state === "failed");
  if (failed && !location.hash.startsWith("#/downloads")) add("error", `${failed.error} (${failed.kind} of ${failed.label})`);
  const result = status.unload.result;
  if (result && result.error) add("error", result.error);
  if (result && result.state !== "stopped") {
    add("error", `Strata error: Unload did not finish: the model is ${result.state}. A new model can be loaded only after it is stopped.`);
  }
  patch($("banners"), ...list);
}

export function setCrumb(...parts) {
  $("crumb").replaceChildren(...parts.flatMap((p, i) => [
    i ? el("span", { class: "rest" }, " / ") : null,
    p.href ? el("a", { href: p.href }, p.text) : el("span", { class: i ? "rest" : "" }, p.text)]).filter((x) => x !== null));
}

/** A page's content area, emptied and filled with these nodes. */
export const showView = (...nodes) => $("view").replaceChildren(...nodes);

/** A short note at the top of the page, under the banners (e.g. how much a delete freed). */
export const addNote = (text) => $("banners").append(banner("note", text));

// Tab icon and title while the server does not answer (user, 2026-12-05): the logo with a red "!" (also on the
// sidebar logo) and "(offline)" after the name, so the name stays readable with many tabs open. The offline icon is
// built from logo.svg at the start, while the server is there: once it is gone, nothing more can be fetched from it.
const TAB_TITLE = document.title;
const TAB_ICON = document.querySelector('link[rel="icon"]');
const ONLINE_ICON = TAB_ICON.href;
let offlineIcon = null;
let tabOffline = false;

export function prepareOfflineIcon() {
  fetch("/logo.svg").then((r) => r.text()).then((svg) => {
    const mark = '<circle cx="49" cy="15" r="14" fill="#dc2626" stroke="#fff" stroke-width="2"/>'
      + '<rect x="46.5" y="5.5" width="5" height="12" rx="2.5" fill="#fff"/><circle cx="49" cy="22.5" r="2.8" fill="#fff"/>';
    offlineIcon = "data:image/svg+xml," + encodeURIComponent(svg.replace("</svg>", mark + "</svg>"));
    if (tabOffline) setTabOffline(true);
  }).catch(() => { /* no offline icon; the title still says it */ });
}

export const isTabOffline = () => tabOffline;

export function setTabOffline(offline) {
  tabOffline = offline;
  document.title = offline ? `${TAB_TITLE} (offline)` : TAB_TITLE;
  TAB_ICON.href = offline && offlineIcon ? offlineIcon : ONLINE_ICON;
  document.body.classList.toggle("offline", offline);   // the same "!" on the logo in the sidebar (style.css)
}

/** The top bar when a poll round failed. */
export function showUnreachable() {
  $("top-dot").className = "dot unknown";
  $("top-state").className = "badge unknown";
  $("top-state").textContent = "web UI not reachable";
}
