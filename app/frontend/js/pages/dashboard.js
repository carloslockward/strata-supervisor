// The start page: the loaded model's live figures, memory in one line, and every config with its model.
import { state } from "../state.js";
import { api, refreshModels } from "../api.js";
import { el, icon, go, badge, banner, card, cardHead, meter, forgetMeter, tile, patch } from "../dom.js";
import { diskName, loadText, speedText } from "../disks.js";
import { GIB, runningCount } from "../units.js";
import { configEntry, catalogRow, isPictureFile, nativeKind, ownFileNames, rowTitle } from "../catalog.js";
import { configGroups } from "../config-groups.js";
import { parkedLines, parkedOf } from "../parked.js";
import { modelState, stateBadge, picturesBadge, progressOf, ownDownload, progressBlock, queueProgress, downloadState, offeredBadge, loadButton, updateLabel, onDemandText } from "../model-state.js";
import { downloadButton } from "./downloads.js";
import { setCrumb, showView } from "../shell.js";
import { draftingWord, parseDraftingNote, probeLine } from "../drafter.js";

// What each tile of the loaded model's card means, shown on hover (user, 2026-12-14). Every tile there needs one:
// liveTile() reports a missing text in the console, so a new tile does not go without it.
export const TILE_HELP = {
  Phase: "What the model is doing now: reading the prompt (blue), thinking or answering (green), idle (green) or "
    + "requests waiting (yellow); red is a state the page does not know. The bar shows how much of the prompt is read, "
    + "or how many tokens are written of the request's maximum.",
  Speed: "Tokens per second. While reading: how fast the prompt is read. While writing: how fast the answer is written "
    + "right now, with this request's mean below. When idle: the last request's writing speed and how fast its prompt was read.",
  Queue: "Requests the model answers right now (\u201crunning\u201d) and those that wait for their turn. How many it answers "
    + "at the same time is set by \u201cParallel requests\u201d in the config; more than that wait here.",
  Context: "How much of the context window the current or last request fills: prompt, earlier messages and answer, "
    + "in tokens, against the most the model can see at once. Tokens \u201cfrom the cache\u201d were kept from an "
    + "earlier request and not read again.",
  Drafter: "Speculative decoding: a small drafter (or the model's own MTP layer) guesses the next tokens and the model "
    + "checks several at once. \u201cKept\u201d are guesses the model accepted; the more it keeps, the faster it writes. "
    + "\u201cStrata measured\u201d is Strata's own test on this PC whether drafting pays off.",
  Experts: "A mixture-of-experts model uses only a few of its many expert blocks for each token. Experts in VRAM are "
    + "the fastest; the GPU also computes experts sent over PCIe from RAM, the CPU those it keeps in RAM or, in low-RAM "
    + "modes, reads from disk. The more are found in VRAM, the faster the answers.",
};

/** Whether a line or a tile is switched on (Settings page, "Dashboard"). */
const shows = (name) => !state.status || state.status.dashboard[name];

/** A row of the loaded model's tiles, [name, tile], without those switched off; null when none is left. */
function tileRow(kind, tiles) {
  const on = tiles.filter(([name]) => shows(name)).map(([, node]) => node);
  return on.length ? el("div", { class: `tiles ${kind} fit` }, ...on) : null;
}

function liveTile(title, badges, text, bar) {
  if (!TILE_HELP[title]) console.error(`Strata Supervisor: the dashboard tile "${title}" has no explanation (TILE_HELP).`);
  return tile(title, badges, text, bar, TILE_HELP[title]);
}

// The live card, and below it every config with its model: Strata's build (on disk when its files are in Strata's
// models folder) or the own GGUF folder in /models (GET /api/model-files).
export function dashboardPage() {
  setCrumb({ text: "Dashboard" });
  const liveBox = el("div");
  const downloadBox = el("div", { class: "hidden" });
  const loadBox = el("div");
  const memBox = el("div");
  const diskBox = el("div");
  const tableBox = el("div", { class: "stack" });
  showView(el("div", { class: "stack" }, liveBox, downloadBox, loadBox, memBox, diskBox, tableBox));
  let files = null;
  let error = null;
  let live = null;       // GET /api/live: { name, metrics, error }
  let liveError = null;  // the request itself failed
  let loadedAt = 0;      // when the files were read last
  let loading = false;
  const groups = configGroups(tableBox, renderConfigs);   // the list's groups, search field and folding

  async function load() {
    if (loading) return;
    loading = true;
    groups.load();
    const wasRunning = updateRunning();
    try { files = await api("/api/model-files"); error = null; } catch (e) { error = e.message; }
    loading = false;
    loadedAt = Date.now();
    // Strata's setup changed which files are old: read the model list again (as the Models page does)
    if (wasRunning && !updateRunning()) await refreshModels();
    renderConfigs();
  }

  // Strata's setup for a newer file (started on the Models page): GET /api/model-files has it in update_run
  const updateRunning = () => Boolean(files && files.update_run && files.update_run.running);

  // Does this config use the file that has a newer one at Strata (an entry with the Models page's update arrow, web/api.py
  // _mark_updates, incl. Qwen4 v2 -> v3)? Every Strata config of the build Strata names, and every one whose build
  // uses that file too (user, 2026-12-15: Inkling's old picture reader is shared by all its builds; only with the
  // picture reader on). Own GGUF folders are left out.
  function usesUpdate(entry, cfg) {
    if (!cfg || cfg.model_path || !entry.update) return false;
    const row = catalogRow(cfg);
    if (!row) return false;
    if (row.family === entry.update.family && row.model === entry.update.model) return true;
    const i = entry.name.indexOf("/");
    const [folder, file] = i < 0 ? [entry.name, ""] : [entry.name.slice(0, i), entry.name.slice(i + 1)];
    if (!file || String(row.folder || "").toLowerCase() !== folder.toLowerCase()) return false;
    if (isPictureFile(file) && cfg.vision === "off") return false;
    return [...(row.files || []).map((x) => x.name), ...(row.old_files || [])].includes(file);
  }
  const updateEntryOf = (cfg) => (files ? (files.strata || []).find((e) => usesUpdate(e, cfg)) || null : null);

  // "update available" in a config's row (user, 2026-12-15): a click opens the Models page at that entry, where its
  // update button is. While Strata's setup runs for it: "updating" and, left of the badges, the same bar as in the
  // card above, so the configs it touches show at a glance. `name` keys the bar per row.
  function updateBadge(entry, name) {
    if (!entry) return [null, null];
    const run = state.status && state.status.update_run;
    const now = Boolean(run && run.running && run.label === entry.name);
    const link = el("a", { href: `#/models/${encodeURIComponent(entry.name)}`, onclick: (e) => e.stopPropagation(),
      title: now ? "Strata is updating this model. Open the Models page."
        : `${entry.update.strata || entry.update.supervisor}\n\nOpen the Models page to update it.` },
    badge(updateLabel(now), "acc"));
    if (!now) return [null, link];
    const p = run.progress;
    const text = p && p.total ? progressText(p) : "Strata's setup is updating…";
    return [el("div", { class: "row-progress" }, el("div", { class: "progress", title: text }, text),
      p && p.total ? meter((100 * p.done) / p.total, `update-row:${name}:${entry.name}:${p.label}`) : null), link];
  }
  const progressText = (p) => `${p.label}: ${(p.done / 1e9).toFixed(2)} of ${(p.total / 1e9).toFixed(2)} GB`;

  // While no model is loaded, the "Loaded model config" card shows a running update instead (user, 2026-12-15): which
  // configs' model, Strata's figures as a bar (status update_run.progress, as on the Models page), a button to its entry.
  function updateCard(run) {
    const entry = files && (files.strata || []).find((e) => e.name === run.label);
    const users = entry ? (state.models ? state.models.configs : []).filter((c) => usesUpdate(entry, c.config)).map((c) => c.name) : [];
    // "Updating <model>", then the configs it touches as a list (user, 2026-12-15)
    const row = entry && entry.update ? (state.models ? state.models.catalog.rows : []).find((r) => r.family === entry.update.family && r.model === entry.update.model) : null;
    const what = row ? rowTitle(row) : entry && entry.update ? `${entry.update.family} ${entry.update.model}` : run.label;
    const p = run.progress;
    return el("div", { class: "line" },
      el("div", { class: "grow col-6" },
        el("div", {}, el("b", {}, `Updating ${what}`)),
        users.length ? el("div", { class: "small" }, "Affected configs:",
          el("ul", { class: "affected" }, ...users.map((n) => el("li", {}, el("a", { href: `#/configs/${n}`, class: "mono" }, n))))) : null,
        el("div", { class: "small muted" }, p && p.total ? progressText(p) : "Strata's setup is updating…"),
        p && p.total ? meter((100 * p.done) / p.total, `update:${run.label}:${p.label}`) : null),
      el("button", { onclick: () => go(`#/models/${encodeURIComponent(run.label)}`) }, icon("open"), "Models"));
  }

  // The same for a config's first download (Downloads page).
  function downloadCard(item) {
    const row = (state.models ? state.models.catalog.rows : []).find((r) => r.family === item.family && r.model === item.model);
    const block = queueProgress(item, "dashboard");
    return el("div", { class: "line" },
      el("div", { class: "grow col-6" },
        el("div", {}, el("b", {}, `Downloading ${row ? rowTitle(row) : item.label}`)),
        el("div", { class: "small" }, "for ", el("a", { href: `#/configs/${item.label}`, class: "mono" }, item.label)), block),
      el("button", { onclick: () => go("#/downloads") }, icon("open"), "Downloads"));
  }

  /** What Strata downloads now, as a card, or null. It takes the "Loaded model config" card's place while none is loaded, and
   * has its own below it while one is (user, 2026-12-30). */
  function runningCard() {
    const dl = state.status && state.status.downloads.running;
    const run = state.status && state.status.update_run;
    if (dl && dl.kind === "download") return card({ title: "Download model" }, downloadCard(dl));
    return run && run.running ? card({ title: "Update model" }, updateCard(run)) : null;   // no badge (user, 2026-12-15)
  }

  async function poll() {
    try { live = await api("/api/live"); liveError = null; } catch (e) { liveError = e.message; }
    renderLive();
  }

  // Strata also counts a build as installed when a config of it runs from an own GGUF folder (--model-path), so
  // only rows with their files in Strata's models folder count here. Families with their own engine keep all builds
  // in one folder: a build is there when its own file is (ownFileNames, also an older name).
  function onDisk(row) {
    if (!files) return false;
    const folder = String(row.folder || "").toLowerCase();
    const names = new Set((files.strata || []).map((e) => e.name.toLowerCase()));
    if (!nativeKind(row)) return names.has(folder);
    return ownFileNames(row).some((n) => names.has(`${folder}/${n}`.toLowerCase()));
  }

  // One config's row: its name (the main thing, user 2026-12-04), its model below it (Strata's build or the own GGUF
  // folder) and everything about it: where the model comes from, on disk or not, no longer offered, its update and the
  // update's bar, pictures, state, load button. Badges stay in the row in every view (user, 2026-12-15: not once on
  // the model and once on the config). In "My groups" the row can be dragged into a group and has a "Move to" menu.
  // A click on the row opens the config.
  function configRow(c, place, moveMenu) {
    const cfg = c.config;
    const own = files && files.own ? files.own : [];
    let modelText, where, kind, onDiskNow = null, extra = null, upd = [null, null], parked = null;
    if (!cfg) {
      modelText = el("span", { class: "error-text" }, c.error);
    } else if (cfg.model_path) {
      const entry = own.find((e) => e.path === cfg.model_path);
      modelText = entry ? entry.name : cfg.model_path;
      where = cfg.model_path;
      kind = "own GGUF";
      onDiskNow = files ? Boolean(entry) : null;
    } else {
      const row = catalogRow(cfg);
      modelText = row ? rowTitle(row) : [cfg.family, cfg.model].filter(Boolean).join(" ");
      where = row ? `${row.family} ${row.model}` : "";
      kind = "Strata";
      // The files only: Strata's "installed" follows its run settings, which can be gone while the files are there
      // (removed at an image update, host/startup.py) and stays old in the catalog cache until it is read again.
      onDiskNow = files && row ? onDisk(row) : null;
      extra = offeredBadge(row);
      // the engine keeps them for the model, so every config of it shows them
      const kept = row && (row.hy41 || row.family !== "hy4-flash") ? parkedOf(files, row.family) : null;
      parked = kept ? parkedLines(kept, load) : null;
      upd = updateBadge(updateEntryOf(cfg), c.name);   // the bar's key per config: two rows with one key jump
    }
    const dl = state.status && state.status.downloads.running;
    if (cfg && dl && dl.kind === "download" && dl.key === c.name) {
      const n = dl.count, f = n && n.total_bytes ? { label: "All files", done: Math.min(n.bytes, n.total_bytes), total: n.total_bytes } : dl.progress;
      const text = f && f.total ? progressText(f) : "Strata's setup is working…";
      upd[0] = el("div", { class: "row-progress" }, el("div", { class: "progress", title: text }, text),
        f && f.total ? meter((100 * f.done) / f.total, `download-row:${c.name}:${dl.id}`) : null);
    }
    const st = modelState(c.name);
    // some of its files are there, others are missing or half (a cancelled download): said while nothing downloads them
    const unfinished = Boolean(c.download && (onDiskNow || c.download.begun)) && st === "stopped" && downloadState(c.name) === null;
    // keyed by its place too: its drag and drop listeners (js/config-groups.js) belong to that group
    return el("div", { class: "row" + (parked ? " with-parked" : ""), onclick: () => go(`#/configs/${c.name}`), title: `Open ${c.name}`, "data-key": `row:${place}:${c.name}` },
      el("span", { class: "dot " + st }),
      el("div", { class: "grow" },
        el("div", { class: "title mono" }, c.name),
        el("div", { class: "sub" }, modelText, where ? el("span", { class: "mono" }, ` · ${where}`) : null)),
      upd[0],
      extra,
      upd[1],
      unfinished ? badge("download not finished", "warn") : onDiskNow === false ? badge("not downloaded yet", "warn") : null,
      kind ? badge(kind, "plain") : null,
      picturesBadge(cfg),
      stateBadge(st),
      moveMenu,
      // far right: load, greyed while another model is loaded; stop (or cancel) only on the loaded one (user, 2026-12-05)
      downloadButton(c.name, false),
      loadButton(c.name, false),
      parked);   // below all of it, over the whole width
  }

  function renderConfigs() {
    const catalog = state.models ? state.models.catalog : { rows: [] };
    const list = groups.build(configRow);
    const notes = [catalog.error ? banner("error", catalog.error) : null, error ? banner("error", error) : null,
      list.error ? banner("error", list.error) : null].filter(Boolean);
    patch(tableBox,
      ...notes,
      el("section", { class: "card", "data-key": "configs" },   // keyed: a note coming above it must not empty the search field
        cardHead({ title: "Model configs", extra: [list.search, list.count], hint: list.tools }),
        el("div", { class: "rows" }, ...list.rows)));
  }

  // The live card: what the loaded model does right now, from Strata's /metrics (strata/metrics.py). At most one model
  // is loaded. Fields an engine does not fill are left out.
  function renderLive() {
    const name = state.status && state.status.model.active;
    const st = name ? modelState(name) : "stopped";
    const extra = name ? [el("a", { href: `#/configs/${name}`, class: "mono" }, name), stateBadge(st)] : [badge("none loaded")];
    const m = live && live.name === name ? live.metrics : null;
    const head = { title: "Loaded model config", extra, hint: m && m.engine.engine ? m.engine.engine : null };
    const err = liveError || (live && live.error);
    // ON_DEMAND: what the API does with the loaded model, under its name (strata/scheduler.py state())
    const od = onDemandText(state.status && state.status.on_demand, Date.now() / 1000);
    const odLine = od ? [el("div", { class: "muted" }, od)] : [];
    const show = (...body) => patch(liveBox, card(head, ...odLine, ...body));
    const running = runningCard(), beside = Boolean(name) && st !== "stopped" && running !== null;
    downloadBox.classList.toggle("hidden", !beside);
    patch(downloadBox, beside ? running : null);
    if (!name || st === "stopped") {
      if (running) patch(liveBox, running);
      else show(el("div", { class: "muted" }, "No model is loaded."));
      return;
    }
    if (st === "loading") {
      // the same progress line and bar as the config page's header (progressOf: Strata's download line), and right of
      // it the loading config's Logs tab, to watch Strata's output (user, 2026-12-05)
      const block = progressBlock(progressOf(state.activeLaunch), ownDownload(), "Live figures show up when the model is ready.");
      block.classList.add("grow");
      show(el("div", { class: "line" }, block, logsButton(name)));
      return;
    }
    if (!m) {
      show(err ? banner("error", err) : el("div", { class: "muted" }, st === "ready" ? "Reading Strata’s figures…"
        : st === "unloading" ? "Unloading." : "Live figures show up when the model is ready."));
      return;
    }
    show(err ? banner("error", err) : null, live.speed_health ? banner("note", live.speed_health) : null, liveTiles(m));
  }

  // The config's Logs tab, from the loading card and next to "Test chat" (user, 2026-12-05)
  function logsButton(name) {
    return el("button", { onclick: () => go(`#/configs/${name}/logs`) }, icon("logs"), "Logs");
  }

  function liveTiles(m) {
    const l = m.live, e = m.engine, last = m.last;
    const num = (x) => (typeof x === "number" ? x.toLocaleString("en") : "–");
    const rate = (x) => (typeof x === "number" ? `${x.toFixed(1)} tok/s` : "–");
    const share = (a, b, tone) => {
      if (typeof a !== "number" || !b) return null;
      const bar = meter((100 * a) / b, `phase:${l.state}`);   // per state: a new request starts from 0, not from the last one's end
      if (tone) bar.classList.add(tone);
      return bar;
    };

    // Colours as in Strata's desktop app (Monitor.tsx, monitor.css; user, 2026-12-10): reading blue, thinking and
    // answering green (the app calls both "Generating"), idle green too, queued yellow, anything else red.
    let phase;
    if (l.state === "reading") {
      phase = liveTile("Phase", [badge("reading the prompt", "phase-read")],
        (l.prompt_total ? `${num(l.prompt_read)} of ${num(l.prompt_total)} tokens read` : "Reading the prompt") +
        (typeof l.elapsed_s === "number" ? `, ${l.elapsed_s.toFixed(1)} s` : "") + (l.prompt_total ? "" : "."),
        share(l.prompt_read, l.prompt_total, "phase-read"));
    } else if (l.state === "generating") {
      phase = liveTile("Phase", [badge(l.phase || "generating", "phase-write")],
        `${num(l.generated)}${l.max_tokens ? ` of at most ${num(l.max_tokens)}` : ""} tokens written` +
        (typeof l.elapsed_s === "number" ? `, ${l.elapsed_s.toFixed(1)} s` : ""), share(l.generated, l.max_tokens, "phase-write"));
    } else if (l.state === "idle" && l.queued > 0) {
      ["phase:reading", "phase:generating"].forEach(forgetMeter);
      phase = liveTile("Phase", [badge(`queued (${num(l.queued)})`, "phase-wait")], "Requests wait for a free slot.", null);
    } else if (l.state === "idle") {
      ["phase:reading", "phase:generating"].forEach(forgetMeter);
      phase = liveTile("Phase", [badge("idle", "phase-write")], "Waiting for a request.", null);
    } else {
      phase = liveTile("Phase", [badge(l.state || "unknown", "phase-error")], "Waiting for a request.", null);
    }
    const busy = l.state === "generating" || l.state === "reading";
    // the last request's read speed: the prompt tokens not taken from the cache over the read time (the desktop app's
    // way, native-monitor.ts)
    const lastRead = last && typeof last.prompt_ms === "number" && last.prompt_ms > 0 && typeof last.prompt_tokens === "number"
      ? Math.max(0, last.prompt_tokens - (last.reused || 0)) / (last.prompt_ms / 1000) : null;
    const lastText = () => `Last request: ${num(last.output_tokens)} token${last.output_tokens === 1 ? "" : "s"} in `
      + `${typeof last.duration_s === "number" ? last.duration_s.toFixed(1) : "–"} s`
      + (lastRead !== null ? `; prompt read at ${rate(lastRead)}` : "") + ".";
    // while reading, the badge is the read speed (tok_s exists only while writing). Workaround for a Strata bug
    // (2026-12-13): prefill_tok_s_mean holds the previous request's figure until the engine's first
    // progress line (so only once prompt_read is there) and is not this request's read speed while writing (left out)
    const speedNow = l.state === "reading" ? (l.prompt_read ? l.prefill_tok_s_mean : null) : l.tok_s;
    const speed = liveTile("Speed", [badge(busy && typeof speedNow === "number" ? rate(speedNow) : !busy && last ? rate(last.decode_tok_s) : "–", "plain")],
      l.state === "reading" ? "Reading the prompt now."
        : busy ? `Writing now; mean of this request ${rate(l.tok_s_mean)}.`
        : last ? lastText() : "No request yet.", null);
    const queueCount = (l.queued || 0) + (l.waiting || 0);
    const queue = liveTile("Queue", [badge(queueCount ? `${queueCount} waiting` : "empty", queueCount ? "warn" : "")],
      `${num(runningCount(l))}${l.parallel ? ` of ${num(l.parallel)}` : ""} running.`, null);
    const ctx = e.max_context ? (100 * m.context_used) / e.max_context : null;
    const context = liveTile("Context", [badge(ctx !== null ? `${ctx.toFixed(ctx < 10 ? 1 : 0)} %` : "–", "plain")],
      `${num(m.context_used)} of ${num(e.max_context)} tokens ${busy ? "in this request" : last ? "in the last request" : "used"}` +
        (typeof l.reused === "number" && l.reused && busy ? `, ${num(l.reused)} from the cache` : "") + ".",
      ctx !== null ? meter(ctx, "context") : null);
    const t = m.totals;
    const totals = typeof t.requests === "number" ? el("p", { class: "muted small flush" },
      `Since the load: ${num(t.requests)} request${t.requests === 1 ? "" : "s"}, ${num(t.prompt_tokens)} tokens in, ${num(t.output_tokens)} out.`) : null;
    // bottom right, under the Context tile: the config's test chat (user, 2026-12-04) and its logs
    const chat = el("button", { onclick: () => go(`#/configs/${live.name}/chat`) }, icon("chat"), "Test chat");
    return el("div", { class: "stack" }, tileRow("four", [["phase", phase], ["speed", speed], ["queue", queue], ["context", context]]),
      expertTiles(m),
      el("div", { class: "line" }, totals, el("div", { class: "grow" }), chat, logsButton(live.name)));
  }

  // Drafter and Experts (user, 2026-12-13): one tile each, only with what the loaded model's engine reports
  // (strata/metrics.py passes the keys on; which engine fills which is up to it). Both tiles always show; without
  // figures they say why (user, 2026-12-13). Lines are grouped with a label column (".who"): a label, its lines beside it.
  function expertTiles(m) {
    const e = m.engine, last = m.last || {}, t = m.totals || {};
    const has = (x) => typeof x === "number";
    const num = (x) => x.toLocaleString("en");
    const pct = (a, b) => Math.round((100 * a) / b);
    const group = (label, rows) => {
      rows = rows.filter(Boolean);
      return rows.length ? [el("b", {}, label), el("span", {}, ...rows.flatMap((r, i) => (i ? [el("br"), r] : [r])))] : [];
    };

    // Drafter, always shown (user, 2026-12-13): Strata's note (Inkling's probe sentence as its figures, any other
    // sentence as it is; js/drafter.js), then how many drafted tokens the model kept, in the last request and since the
    // load. A line without figures says why: drafting off, no drafted tokens yet (Strata's own warm-up request after the
    // load drafts nothing), no measurement (only Inkling's probe writes one), or no values from Strata at all.
    const note = typeof e.drafting_note === "string" && e.drafting_note.trim() ? e.drafting_note.trim() : null;
    const probe = parseDraftingNote(note);
    const offered = has(last.drafts_offered) && last.drafts_offered > 0 ? last.drafts_offered : null;
    const tOffered = has(t.drafts_offered) && t.drafts_offered > 0 ? t.drafts_offered : null;
    const share = offered ? pct(last.drafts_accepted || 0, offered) : null;
    const cfg = (configEntry(state.status && state.status.model.active) || {}).config || {};
    const kind = draftingWord(e, cfg.mtp, offered !== null || tOffered !== null);
    const off = probe ? !probe.on : kind === "off";
    // all three lines always (user, 2026-12-13); a line without figures says why
    const none = off ? "none, drafting is off" : kind !== null ? "no drafted tokens yet" : "no values delivered by Strata";
    const draftRows = [
      ...(probe ? group("Strata measured:", [probeLine(probe)])
        : note ? group("Strata:", [note]) : group("Strata measured:", ["no measurement"])),
      ...group("Last request:", [offered ? `${num(last.drafts_accepted || 0)} of ${num(offered)} drafted tokens kept (${share} %)` : none]),
      ...group("Since the load:", [tOffered ? `${num(t.drafts_accepted || 0)} of ${num(tOffered)} (${pct(t.drafts_accepted || 0, tOffered)} %)` : none]),
    ];
    const drafter = liveTile("Drafter", [
      !off && kind ? badge(kind, "plain") : null,
      off ? badge("off", "plain") : share !== null ? badge(`${share} % kept`, "plain") : null,
    ], el("span", { class: "who" }, ...draftRows),
    share !== null ? meter(share, "drafter") : null);

    // Experts, grouped by who computes them (Strata's server.py, docs/DETAILS.md "--pcie-frac", HOW_IT_WORKS.md): the
    // GPU computes the experts in VRAM (hit_rate: the VRAM share of the experts looked up) and those sent over PCIe from
    // RAM (pcie_share, of all routed experts); the CPU computes the others in place, from RAM (ram_blobs) or read from
    // disk (file_blobs, file_mb; low-RAM modes). Shares and counts as Strata gives them.
    const slots = has(e.expert_slots) ? e.expert_slots : null, total = has(e.experts) ? e.experts : null;
    // a second card as helper: Strata's figures are the main card's, the helper's come from the engine's log (engine_report.py);
    // for NemoChonk Strata's number is the main card's too, but its MiB are both cards' (in_cache_mib)
    const helper = (live && live.helper_experts) || null;
    const allMib = has(e.expert_cache_mib) ? e.expert_cache_mib : null;
    const mib = allMib !== null && helper && helper.in_cache_mib ? Math.max(0, allMib - helper.gib * 1024) : allMib;
    const onCard = (n, gb) => `${n !== null ? `${num(n)}${total ? ` of ${num(total)}` : ""} experts` : "experts"}${gb ? ` (${gb} GB)` : ""}`;
    const onHelper = helper && (has(helper.count) ? helper.count : has(helper.share) && total ? Math.round(helper.share * total) : null);
    const hit = has(last.hit_rate) ? last.hit_rate : null, pcie = has(last.pcie_share) ? last.pcie_share : null;
    const ram = has(last.ram_blobs) ? last.ram_blobs : null, disk = has(last.file_blobs) ? last.file_blobs : null;
    const diskMb = has(last.file_mb) ? last.file_mb : null;
    let experts = null;
    if (slots !== null || hit !== null || pcie !== null || ram !== null || disk !== null) {
      const gpu = [
        ...(helper && slots !== null
          ? [`main card: ${onCard(slots, mib && (mib / 1024).toFixed(1))}`, `helper card: ${onCard(onHelper, helper.gib.toFixed(1))}`]
          : [slots !== null ? `${num(slots)}${total ? ` of ${num(total)}` : ""} experts ${mib ? `(${(mib / 1024).toFixed(1)} GB in VRAM)` : "in VRAM"}` : null]),
        hit !== null || pcie ? "last request: " + [
          hit !== null ? `${(100 * hit).toFixed(1)} % found in VRAM` : null,
          pcie ? `${(100 * pcie).toFixed(1)} % over PCIe from RAM` : null,
        ].filter(Boolean).join(", ") : null,
      ];
      const cpu = [
        ram !== null ? `${num(ram)} from RAM` : null,
        disk !== null ? `${num(disk)} from disk${diskMb ? ` (${(diskMb / 1024).toFixed(1)} GB)` : ""}` : null,
      ];
      experts = liveTile("Experts", [hit !== null ? badge(`${(100 * hit).toFixed(1)} % from VRAM`, "plain") : null],
        el("span", { class: "who" }, ...group("GPU:", gpu), ...group("CPU:", cpu)),
        hit !== null ? meter(100 * hit, "experts") : null);
    } else {
      // the tile stays when the engine reports none of these (Inkling, Qwen4's own builds), so it is clear that Strata
      // sent nothing, not that the page left something out (user, 2026-12-13)
      experts = liveTile("Experts", [], "No values delivered by Strata for this model.", null);
    }
    return tileRow("two", [["drafter", drafter], ["experts", experts]]);
  }

  // Memory in one line (user, 2026-12-05): each card's VRAM, RAM and swap, the same figures as the Hardware page,
  // from /api/status. The card title opens the Hardware page.
  function renderMemory() {
    const status = state.status;
    memBox.classList.toggle("hidden", !shows("memory"));
    if (!status || !shows("memory")) { patch(memBox); return; }
    const gib = (bytes) => (bytes / GIB).toFixed(1);
    const head = (label, ...rest) => el("div", { class: "mem-h" }, el("span", { class: "mem-label" }, label), ...rest);
    const item = (label, used, total, unit) => el("div", { class: "mem-item", title: `${label}: ${used} of ${total} ${unit} used` },
      head(label, el("span", { class: "mono" }, `${used} / ${total} ${unit}`)),
      meter(Number(total) ? (100 * Number(used)) / Number(total) : 0, `memory:${label}`));
    const plain = (label, text) => el("div", { class: "mem-item" }, head(label, text));
    const mem = status.memory || {};
    const items = [
      ...status.gpus.map((g) => g.vram_total_mib
        ? item(`${g.index} · ${g.name}`, ((g.vram_used_mib || 0) / 1024).toFixed(1), (g.vram_total_mib / 1024).toFixed(1), "GiB")
        : plain(`${g.index} · ${g.name}`, "VRAM unknown")),
      mem.total ? item("RAM", gib(mem.total - mem.available), gib(mem.total), "GiB") : null,
      mem.swap_total ? item("Swap", gib(mem.swap_total - mem.swap_free), gib(mem.swap_total), "GiB") : plain("Swap", "none"),
    ].filter(Boolean);
    patch(memBox, el("section", { class: "card" },
      el("div", { class: "card-body mem-line" }, el("a", { class: "mem-title", href: "#/hardware", title: "Open the Hardware page" }, "Memory"),
        el("div", { class: "mem-grid" }, ...items))));
  }

  // How busy the chips are, above the memory line and in its grid (user, 2026-12-10): card N's load stands over its
  // VRAM, the server's CPU over RAM. Cards from status.gpus (load_pct: nvidia-smi utilization.gpu, AMD
  // gpu_busy_percent), CPU from status.cpu_load (the server's CPU load, all cores, host/cpu.py).
  function renderLoad() {
    const status = state.status;
    loadBox.classList.toggle("hidden", !shows("load"));
    if (!status || !shows("load")) { patch(loadBox); return; }
    // Above the bar the name and, right, temperature and power ("62 °C | 180 W"); below it, left, the load in %
    // (user, 2026-12-15). A value the server cannot read is simply left out here (the Hardware page says "unknown").
    const has = (x) => typeof x === "number";
    const extras = (temp, watt) => [has(temp) ? `${temp} °C` : null, has(watt) ? `${watt} W` : null].filter(Boolean).join(" | ");
    const item = (label, pct, more, title) => el("div", { class: "mem-item", title },
      el("div", { class: "mem-h" }, el("span", { class: "mem-label" }, label), more ? el("span", { class: "mono" }, more) : null),
      meter(pct || 0, `load:${label}`),
      el("div", { class: "mem-under mono" }, has(pct) ? `${Math.round(pct)} %` : "load unknown"));
    const cpu = status.cpu_load || {};
    const items = [
      ...status.gpus.map((g) => item(`${g.index} · ${g.name}`, g.load_pct, extras(g.temp_c, g.power_w),
        `${g.index} · ${g.name}` + (has(g.load_pct) ? `: ${g.load_pct} % busy` : ""))),
      item("CPU", cpu.pct, extras(status.cpu_temp_c, null), `CPU load of the whole server${cpu.cpus ? `, ${cpu.cpus} cores` : ""}`),
    ];
    patch(loadBox, el("section", { class: "card" },
      el("div", { class: "card-body mem-line" }, el("a", { class: "mem-title", href: "#/hardware", title: "Open the Hardware page" }, "Load"),
        el("div", { class: "mem-grid" }, ...items))));
  }

  // The disks chosen on the Settings page, drawn like the load line (user, 2027-01-02): above the bar read and write
  // speed, below it the load. Nothing while none is chosen or "Show on Dashboard" is off.
  function renderDisks() {
    const disks = state.status && state.status.disks;
    const shown = Boolean(disks && disks.length && shows("disks"));
    diskBox.classList.toggle("hidden", !shown);
    if (!shown) { patch(diskBox); return; }
    const items = disks.map((d) => el("div", { class: "mem-item", title: diskName(d), "data-key": d.id },
      el("div", { class: "mem-h" }, el("span", { class: "mem-label" }, diskName(d)),
        d.found ? el("span", { class: "mono" }, `R ${speedText(d.read_bps)} | W ${speedText(d.write_bps)}`) : null),
      meter(d.busy_pct || 0, `disk:${d.id}`),
      el("div", { class: "mem-under mono" }, d.found ? loadText(d) : "not found")));
    patch(diskBox, el("section", { class: "card" },
      el("div", { class: "card-body mem-line" }, el("a", { class: "mem-title", href: "#/hardware", title: "Open the Hardware page" }, "Disks"),
        el("div", { class: "mem-grid" }, ...items))));
  }

  // A load can download a model and an unload ends one: read the files again when the loaded model or its state changes,
  // and when an entry of the download queue has started or ended.
  const modelKey = () => (state.status ? `${state.status.model.active}|${state.status.model.state}|${state.status.model.launch_running}|`
    + `${(state.status.downloads.running || {}).id}` : "");
  let seen = modelKey();
  function update() {
    const now = modelKey();
    if (now !== seen) { seen = now; load(); }
    // Strata's setup for a newer file (also one started on another page or browser; /api/status has update_run): the
    // files every 2 s as on the Models page, for the update's bar, and once more after it ended
    else if ((updateRunning() || (state.status.update_run && state.status.update_run.running)) && Date.now() - loadedAt >= 2000) load();
    else renderConfigs();
    renderLive();
    renderLoad();
    renderMemory();
    renderDisks();
  }

  renderLoad();
  renderMemory();
  renderDisks();
  load();
  poll();
  return { update, poll };
}
