// The state of the loaded model, its progress line, and load and unload from every page.
import { state, refresh, redraw } from "./state.js";
import { api } from "./api.js";
import { el, icon, badge, meter } from "./dom.js";
import { seesPictures, configEntry } from "./catalog.js";

/** A build Strata no longer offers: red when Strata's launch refuses it (catalog.py `loadable`, e.g. old Inkling
 * builds in Strata 0.2.29), yellow when it still loads. `short` for the form's model picker. Null for an offered build. */
export function offeredBadge(row, short) {
  if (!row || row.offered !== false) return null;
  if (row.loadable === false) return badge(short ? "cannot be loaded" : "no longer offered, Strata cannot load it", "bad");
  return badge(short ? "no longer offered" : "no longer offered by Strata", "warn");
}

/** Free space where Strata downloads, read with the download bar (status.model.download.free_bytes). Shown while a
 * download runs and, like ownDownload(), up to 15 s after the folder last grew, so it does not flicker between polls. */
export function freeSpace() {
  const d = state.status && state.status.model.download;
  if (!d || typeof d.free_bytes !== "number" || !(downloading() || Date.now() - lastGrowth <= GROWTH_WINDOW_MS)) return null;
  return `Strata Supervisor info: ${(d.free_bytes / 1e9).toFixed(1)} GB free on the data disk`;
}

export function modelState(name) {
  const status = state.status;
  if (!status) return "stopped";
  const m = status.model;
  if (m.active !== name) return "stopped"; // only the active model is asked live (IMPLEMENTATION.md, 5.5)
  if (m.busy) return "unloading";
  if (m.launch_running) return "loading";
  return m.state || "unknown";
}

export const stateText = (st) => {
  if (st === "stopped") return "idle";
  return st === "loading" && downloading() ? "loading (downloading)" : st;
};
export const stateBadge = (st) => badge(stateText(st), st);
export const picturesBadge = (cfg) => (seesPictures(cfg) ? badge("pictures", "plain") : null);

export function canLoad() {
  const status = state.status;
  if (!status) return false;
  const m = status.model;
  return status.checks.can_load && !m.busy && !m.launch_running && (!m.active || m.state === "stopped") && !state.pendingLoad
    && !status.downloads.running;
}

/** Whether something of this config's model is missing on the disk and Strata can download it (web/api.py _to_download()). */
export function canDownload(name) {
  const entry = configEntry(name);
  if (!entry || !entry.download || !state.status || !state.status.checks.can_load) return false;
  return modelState(name) === "stopped";
}

/** For the question before a download or an update: what it means for the loaded model, or "" (user, 2026-12-30). `waits`:
 * it starts only after that model's unload, so it slows nothing down. */
export function loadedNote(waits = false) {
  const held = state.status && state.status.downloads.held_back;   // the Settings page's section Downloads
  if (held && !waits) return `\n\nIt does not start yet, because of the settings for downloads (${held.replace(/^waiting: /, "")}).`;
  const name = state.status && state.status.model.active;
  if (!name || modelState(name) === "stopped") return "";
  return "\n\n" + (waits ? `${name} is loaded and uses files of the same model family: this starts after you have unloaded it.`
    : `${name} is loaded and keeps running. It may answer more slowly while this downloads, above all if it reads from the same disk.`);
}

/** What a paused entry of the queue says: "paused", or that the disk has no room for it. */
export const heldText = (item) => (item.no_room ? "no space" : "paused");

/** Where a config's download stands in the queue ("downloading", "queued 2"), or null. */
export function downloadState(name) {
  const d = state.status && state.status.downloads;
  if (!d) return null;
  if (d.running && d.running.kind === "download" && d.running.key === name) {
    const c = d.running.count;
    return ["cancelling", "pausing"].includes(d.running.state) ? d.running.state : c && c.total_bytes ? `downloading ${Math.floor(Math.min(100, (100 * c.bytes) / c.total_bytes))} %` : "downloading";
  }
  const i = d.waiting.findIndex((x) => x.kind === "download" && x.key === name);
  return i < 0 ? null : d.waiting[i].held ? heldText(d.waiting[i]) : `queued ${i + 1}`;
}

// The queue's running entry has ended since the last poll: what is on the disk has changed.
let lastRunning = null;
export function downloadEnded() {
  const run = state.status.downloads.running, before = lastRunning;
  lastRunning = run ? run.id : null;
  return before !== null && before !== lastRunning;
}

// The last progress line of the running launch. Strata says "Downloading the model files" for a new
// download and "Getting the model files" when it resumes one; "Downloading the picture reader" while it fetches the
// picture reader after the model files, with the figures of model and reader together (runner.py, Strata 0.2.29).
const PROGRESS = /(Downloading the model files|Getting the model files|Downloading the picture reader|Checking that the model files are complete[^:]*|Downloading the draft layer[^:]*):\s*([\d.]+) of ([\d.]+) GB/;
export function progressOf(lines) {
  for (let i = lines.length - 1; i >= 0; i--) {
    const line = lines[i].trim();
    const m = PROGRESS.exec(line);
    if (m) return { text: line, pct: Math.min(100, (100 * Number(m[2])) / Number(m[3])) };
    if (line && !line.startsWith("[")) return { text: line, pct: null };
  }
  return null;
}

/** A line of the launch output as the page shows it: Strata's words behind "Strata info:", as everywhere (user, 2026-12-29);
 * a line of our own (launch_notes.py) has its tag already. */
export const taggedLine = (text) => (/^Strata (Supervisor )?(info|error):/.test(text) ? text : `Strata info: ${text}`);

// Second sign of a download: the model's folder grows between two polls (status.model.download). A model that is
// already on disk and only loads into memory does not count.
let lastDownloadBytes = null, folderGrowing = false, lastGrowth = 0;
export function trackDownload() {
  const d = state.status && state.status.model.download;
  const bytes = d ? d.bytes : null;
  folderGrowing = bytes !== null && lastDownloadBytes !== null && bytes > lastDownloadBytes;
  if (folderGrowing) lastGrowth = Date.now();
  lastDownloadBytes = bytes;
}

// The Supervisor's own count of the build's download (status.model.download: every file of the build, read from its
// folder, model_files.files_bytes()). Strata's progress line counts the model files only, not Inkling-2-Mini's drafter
// dflash2.safetensors (strata_mcp.py files_progress(), Strata 0.2.29), so its bar sits at 100 % while that file still
// loads. Shown only where it adds something: the folder grew in the last 15 s (Strata writes its piece list every
// 5 s), a file is still missing, and Strata's own line has no figure below 99.5 %.
// `strata launch` writes that line only every 10 % (strata_cli/launch/cmd.py _printer(), Strata 0.2.40), so on a big
// build it stands still for a long time (DeepSeek-V4.1-Flash-1214: 22 GB; Qwen3.6: 2.4 GB). From BIG_BYTES on our count shows for the
// whole download, where it is exact (web/api.py _download_size()): also while a file is being written behind another
// line of Strata's ("The model files are on this computer; checking them" while the Engram table loads).
const GROWTH_WINDOW_MS = 15000;
const BIG_BYTES = 10e9;
const STRATA_DOWNLOADS = /^(Downloading|Getting) the (model files|picture reader)/;
export function ownDownload() {
  const d = state.status && state.status.model.download;
  if (!d || !(d.total_bytes > 0) || d.bytes >= d.total_bytes) return null;
  const p = progressOf(state.activeLaunch);
  const big = d.exact === true && d.total_bytes >= BIG_BYTES && (d.writing === true || (p !== null && STRATA_DOWNLOADS.test(p.text)));
  if (!big && (Date.now() - lastGrowth > GROWTH_WINDOW_MS || (p && p.pct !== null && p.pct < 99.5))) return null;
  const gb = (b) => (b / 1e9).toFixed(2);
  return { text: `Strata Supervisor info: all files of this build: ${gb(d.bytes)} of ${gb(d.total_bytes)} GB`,
    pct: (100 * d.bytes) / d.total_bytes };
}

// Whether the active launch downloads right now: Strata's own progress line says so, or the folder grows. While our own
// bar shows, too: Strata writes its piece list every 5 s, so the folder does not grow at every poll and the badge
// would jump between "loading" and "loading (downloading)".
export const strataDownloads = () => Boolean(state.status && state.status.model.launch_running && downloading());
function downloading() {
  const p = progressOf(state.activeLaunch);
  return folderGrowing || ownDownload() !== null || Boolean(p && STRATA_DOWNLOADS.test(p.text));
}

// The button answers at once: "Loading…" and greyed (every other Load too) until the server's state says loading,
// so a second click cannot start anything (user, 2026-12-16: the click seemed lost for a moment).
async function load(name) {
  state.pendingLoad = name;
  redraw();
  try { await api(`/api/models/${name}/load`, {}); await refresh(); }
  catch (e) { alert(e.message); }
  finally { state.pendingLoad = null; redraw(); }
}

export async function unloadActive() {
  const m = state.status.model;
  if (!m.active) return;
  if (!confirm(m.launch_running ? `Cancel loading ${m.active}?` : `Unload ${m.active}?`)) return;
  state.pendingUnload = true;
  redraw();
  try { await api("/api/unload", {}); await refresh(); } catch (e) { alert(e.message); }
  finally { state.pendingUnload = false; redraw(); }
}

export function loadButton(name, withText) {
  const st = modelState(name);
  if (state.status && state.status.model.active === name && st !== "stopped") {
    const label = st === "unloading" || state.pendingUnload ? "Unloading…" : st === "loading" ? "Cancel" : "Unload";
    // icon buttons in the colours of the Models page: green play like its update arrow, red stop like its trash (user, 2026-12-05)
    return el("button", { class: withText ? "danger big" : "icon danger", title: label, disabled: st === "unloading" || state.pendingUnload,
      onclick: (e) => { e.stopPropagation(); unloadActive(); } }, icon("stop"), withText ? label : null);
  }
  const cfg = (configEntry(name) || {}).config;
  const pending = state.pendingLoad === name;
  return el("button", { class: withText ? "primary big" : "icon ok", title: pending ? "Loading…"
    : state.status && state.status.downloads.running ? "A download is running. Wait for it, or cancel it on the Downloads page." : "Load", disabled: !canLoad() || !cfg,
    onclick: (e) => { e.stopPropagation(); load(name); } }, icon("play"), withText ? (pending ? "Loading…" : "Load") : null);
}

/** Strata's progress line of a running launch, with a bar when it gives figures, and below it the Supervisor's own
 * count of the build's files when that adds something (ownDownload()). Either may be null. Each line sits close on top
 * of its bar, with more room to the next line, so it is clear which text belongs to which bar (user, 2026-12-15).
 * `waiting`: the text while Strata has not written a progress line yet (the dashboard's loading card). */
export function progressBlock(prog, own, waiting = null) {
  const free = freeSpace();
  return el("div", { class: "progress-block" },
    prog ? pair(taggedLine(prog.text), prog.pct !== null ? meter(prog.pct, "progress:strata") : null)
      : waiting ? el("div", { class: "small muted" }, waiting) : null,
    own ? pair(own.text, meter(own.pct, "progress:own")) : null,
    // the free space is general information, not about one bar: set further apart (user, 2026-12-15)
    free ? el("div", { class: "small muted progress-free" }, free) : null);
}

const pair = (text, bar) => el("div", { class: "progress-pair" }, el("div", { class: "small muted" }, text), bar);

/** The same block for the running entry of the download queue (status.downloads): Strata's line, our count of the build's
 * files where it says more (a build of one file: Strata's own bar says it already), the free space. `place` names the bars. */
export function queueProgress(item, place) {
  const gb = (b) => (b / 1e9).toFixed(2);
  const p = item.progress, c = item.count, free = state.status.downloads.free_bytes;
  const same = p && c && Math.abs(p.total - c.total_bytes) < c.total_bytes / 100;
  return el("div", { class: "progress-block" },
    p && p.total ? pair(`Strata info: ${p.label}: ${gb(p.done)} of ${gb(p.total)} GB`, meter((100 * p.done) / p.total, `${place}:${item.id}:${p.label}`))
      : el("div", { class: "small muted" }, "Strata's setup is working…"),
    c && c.total_bytes && !same ? pair(`Strata Supervisor info: all files of this build: ${gb(Math.min(c.bytes, c.total_bytes))} of ${gb(c.total_bytes)} GB`,
      meter((100 * c.bytes) / c.total_bytes, `${place}:${item.id}:all`)) : null,
    typeof free === "number" ? el("div", { class: "small muted progress-free" }, `Strata Supervisor info: ${(free / 1e9).toFixed(1)} GB free on the data disk`) : null);
}

// The badge of a Models page entry with the button (web/api.py _mark_updates): a newer file.
export const updateLabel = (running) => (running ? "updating" : "update available");

// The on-demand line of the Loaded model card (ON_DEMAND, status.on_demand from strata/scheduler.py state()): what the
// API is doing with the loaded model. Null when the mode is off or nothing is loaded. `nowS` is unix seconds.
export function onDemandText(od, nowS) {
  if (!od || !od.enabled) return null;
  if (od.phase === "loading") return od.queued ? `${od.queued} API request${od.queued === 1 ? "" : "s"} waiting for this load.` : null;
  if (od.phase === "unloading") return "Unloading.";
  if (od.phase !== "ready") return null;
  if (od.leases > 0) return `In use by ${od.leases} API request${od.leases === 1 ? "" : "s"}.`;
  if (od.expires_at == null) return od.idle_unload === false ? "Stays loaded until unloaded (IDLE_UNLOAD is off)." : null;
  const left = Math.max(0, od.expires_at - nowS);
  return `Unloads in ${left >= 90 ? `${Math.round(left / 60)} min` : `${Math.ceil(left)} s`} when unused.`;
}
