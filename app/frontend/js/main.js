// Strata Supervisor web UI, the entry point (index.html). Plain JS modules, no build step: the router, the poll loop,
// and the controls of the frame (theme, sidebar width, folding the config list, API key).
import { state, onRefresh, onRedraw } from "./state.js";
import { api, refreshModels } from "./api.js";
import { $, ICONS, go } from "./dom.js";
import { downloadEnded, trackDownload } from "./model-state.js";
import { navAction, renderShell, prepareOfflineIcon, isTabOffline, setTabOffline, showUnreachable } from "./shell.js";
import { DISCARD } from "./toml-view.js";
import { loadViews, onViews, setView, viewOf } from "./page-views.js";
import { setupTheme } from "./theme.js";
import { renderVersions } from "./changelog.js";
import { dashboardPage } from "./pages/dashboard.js";
import { configsPage } from "./pages/configs.js";
import { configPage } from "./pages/config.js";
import { modelFilesPage } from "./pages/model-files.js";
import { downloadsPage } from "./pages/downloads.js";
import { logsPage } from "./pages/logs.js";
import { hardwarePage } from "./pages/hardware.js";
import { settingsPage } from "./pages/settings.js";
import { newConfigPage } from "./settings/form.js";

// ---- router and polling

// Views that show what is on disk (Models page, config list, a new or saved config's form) ask Strata for its list
// again when opened; there is no timer for it (user, 2026-12-13, web/api.py _catalog_cache). Asking takes about half a
// second or more (Strata's Python starts each time). The two lists show at once with the list they have and are
// brought up to date when the answer comes (user, 2026-12-16); the forms wait for it, so they start from it.
const FRESH_FIRST = (parts) => parts[0] === "new" || (parts[0] === "configs" && parts[1] && parts[2] === "settings");
const FRESH_AFTER = (parts) => parts[0] === "models" || (parts[0] === "configs" && !parts[1]);
let routeSeq = 0;

// While a page waits for that answer, the page before stays, greyed with a turning ring (style.css, #view.waiting;
// user, 2026-12-16), so the click shows at once. Only after WAIT_MARK_MS: a quick answer does not make it flash.
const WAIT_MARK_MS = 150;
let waitTimer = null;
function stopWaiting() {
  clearTimeout(waitTimer);
  $("view").classList.remove("waiting");
}

async function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const seq = ++routeSeq;
  stopWaiting();
  if (FRESH_FIRST(parts)) {
    waitTimer = setTimeout(() => $("view").classList.add("waiting"), WAIT_MARK_MS);
    await refreshModels(true);
    if (seq !== routeSeq) return;   // another hash change came meanwhile: that one renders
    stopWaiting();
  }
  if (parts[0] === "configs" && parts[1]) state.view = configPage(decodeURIComponent(parts[1]), parts[2]);
  else if (parts[0] === "models") state.view = modelFilesPage(parts[1] ? decodeURIComponent(parts[1]) : null);
  else if (parts[0] === "downloads") state.view = downloadsPage();
  else if (parts[0] === "new") state.view = newConfigPage();
  else if (parts[0] === "logs") state.view = logsPage();
  else if (parts[0] === "hardware") state.view = hardwarePage();
  else if (parts[0] === "settings") state.view = settingsPage(parts[1]);
  else if (parts[0] === "configs") state.view = configsPage();
  else state.view = dashboardPage();
  renderShell();
  if (FRESH_AFTER(parts)) {
    await refreshModels(true);
    if (seq !== routeSeq) return;
    renderShell();
    if (state.view && state.view.update) state.view.update();
  }
}

/** VRAM other programs use while no model is loaded: the estimates subtract it (estimate.js, othersMib). */
function noteIdleVram() {
  const s = state.status;
  if (!s.model.active) state.idleVramUsed = Object.fromEntries(s.gpus.map((g) => [g.index, g.vram_used_mib || 0]));
}

async function tick() {
  try {
    const before = state.status ? JSON.stringify(state.status.model) : "";
    state.status = await api("/api/status");
    renderVersions(state.status.versions);
    const m = state.status.model;
    noteIdleVram();
    trackDownload();
    state.activeLaunch = m.active && (m.launch_running || m.busy) ? (await api(`/api/logs/${m.active}`)).launch : [];
    const ended = downloadEnded();
    if (ended || (before && before !== JSON.stringify(state.status.model))) await refreshModels();
    renderShell();
    const view = state.view;
    if (view && view.update) view.update();
    if (view && view.poll) view.poll();
    if (isTabOffline()) setTabOffline(false);
  } catch (e) {
    console.error(e);
    if (e.offline !== isTabOffline()) setTabOffline(Boolean(e.offline));
    showUnreachable();
  }
}
onRefresh(tick);
onRedraw(() => {
  if (!state.status) return;
  renderShell();
  if (state.view && state.view.update) state.view.update();
});

// ---- the frame's controls

// Sidebar width: drag its right edge (180 to 480 px), double-click for the default 240 px. Kept in this browser only,
// like the theme (user, 2026-12-04).
const SIDE_W = { min: 180, max: 480, normal: 240 };
function setSideWidth(px, keep) {
  const w = Math.round(Math.max(SIDE_W.min, Math.min(SIDE_W.max, px)));
  $("app").style.setProperty("--side-w", `${w}px`);
  if (keep) try { localStorage.setItem("side-width", String(w)); } catch (e) { /* private mode */ }
}

function setupSidebar() {
  $("toggle-side").addEventListener("click", () => $("app").classList.toggle("collapsed"));
  try { const w = Number(localStorage.getItem("side-width")); if (w) setSideWidth(w, false); } catch (e) { /* private mode */ }
  const grip = $("side-grip");
  grip.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    grip.setPointerCapture(e.pointerId);
    grip.classList.add("dragging");
  });
  grip.addEventListener("pointermove", (e) => { if (grip.hasPointerCapture(e.pointerId)) setSideWidth(e.clientX, false); });
  grip.addEventListener("pointerup", (e) => {
    if (grip.hasPointerCapture(e.pointerId)) { grip.releasePointerCapture(e.pointerId); setSideWidth(e.clientX, true); }
  });
  grip.addEventListener("lostpointercapture", () => grip.classList.remove("dragging"));
  grip.addEventListener("dblclick", () => {
    setSideWidth(SIDE_W.normal, false);
    try { localStorage.removeItem("side-width"); } catch (e) { /* private mode */ }
  });
}

// The config list under "Model configs" folds with the caret next to the + (user, 2026-12-05); kept on the
// server (page-views.js). The entry itself still opens the config list page.
function setupConfigList() {
  const fold = navAction("caret", "", () => {
    setView("sidebar", { configs_folded: !viewOf("sidebar").configs_folded });
    show();
  });
  fold.classList.add("fold");
  function show() {
    const folded = viewOf("sidebar").configs_folded;
    $("model-nav").classList.toggle("folded", folded);
    fold.classList.toggle("folded", folded);
    fold.title = folded ? "Show the configs" : "Hide the configs";
  }
  show();
  onViews(show);
  document.querySelector('.nav[data-route="configs"]').append(navAction("plus", "New config", () => go("#/new")), fold);
}

function setupKeyButton() {
  $("show-key").addEventListener("click", async () => {
    const key = $("key");
    if (!key.classList.contains("hidden")) { key.classList.add("hidden"); $("show-key").textContent = "API key"; return; }
    try { key.textContent = (await api("/api/key", {})).api_key || "none"; key.classList.remove("hidden"); $("show-key").textContent = "Hide key"; }
    catch (e) { alert(e.message); }
  });
}

prepareOfflineIcon();
setupTheme();
document.querySelectorAll("[data-icon]").forEach((n) => { n.innerHTML = ICONS[n.dataset.icon]; });  // constant markup
setupSidebar();
setupKeyButton();
setupConfigList();
// Unsaved text in a TOML View (toml-view.js): ask before another page, a reload or a closed tab drops it. "No" puts the
// address back; the page is still the old one.
const unsaved = () => Boolean(state.view && state.view.unsaved && state.view.unsaved());
window.addEventListener("hashchange", (e) => {
  if (unsaved() && !confirm(DISCARD)) { history.replaceState(null, "", e.oldURL); return; }
  route();
});
window.addEventListener("beforeunload", (e) => { if (unsaved()) e.preventDefault(); });

(async () => {
  await Promise.all([refreshModels(), loadViews()]);
  try {
    state.status = await api("/api/status");
    noteIdleVram();
  } catch (e) { /* tick reports it */ }
  route();
  // One request round at a time: the next starts 2 s after the last one ended, so slow answers
  // (a busy `strata runtime status`) never pile up.
  for (;;) {
    await tick();
    await new Promise((r) => setTimeout(r, 2000));
  }
})();
