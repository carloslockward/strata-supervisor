// The Models page: the files on disk, Strata's downloads and the own GGUF folders, with update and delete.
import { state, refresh } from "../state.js";
import { api, refreshModels } from "../api.js";
import { el, icon, badge, cardHead, meter, patch, searchField, textMatches } from "../dom.js";
import { GIB, gib } from "../units.js";
import { catalogRow, groupOf, isPictureFile, namesBuild, nativeKind, ownFileNames, rowTitle } from "../catalog.js";
import { setCrumb, showView, addNote } from "../shell.js";
import { heldText, loadedNote, offeredBadge, strataDownloads, updateLabel } from "../model-state.js";
import { parkedRow } from "../parked.js";

const UPDATING_TITLE = "Updating: Strata's setup is downloading the newer file";

// "Strata info: text" as two lines: who says it, bold, then the text (core/messages.py prefixes).
function taggedBlock(text) {
  const m = /^(Strata(?: Supervisor)? (?:info|error):)\s*(.*)$/s.exec(text || "");
  return m ? el("div", {}, el("b", {}, m[1]), el("div", {}, m[2])) : el("div", {}, text);
}
const updateInfo = (entry) => el("div", { class: "info-box" }, ...[entry.update.strata, entry.update.supervisor].filter(Boolean).map(taggedBlock));
const configs = () => (state.models ? state.models.configs : []);
// "<family folder>/<rest>": the rest is a file, a folder, or main/<build> (Qwen4 on Strata's main engine, 0.2.33).
const splitName = (name) => { const i = name.indexOf("/"); return i < 0 ? [name, ""] : [name.slice(0, i), name.slice(i + 1)]; };
const sizeOf = (entries) => entries.reduce((n, e) => n + e.size_bytes, 0);

// What the search finds a row by, set on the newly built row and read before it goes on the page (searched()).
const findBy = (node, ...texts) => { node.findBy = texts.filter(Boolean).join(" "); return node; };

// `#/models/<entry name>` (the dashboard's "update available"): scroll to that entry and mark it for a few seconds.
const FOCUS_MS = 4000;

const runningId = () => { const d = state.status && state.status.downloads; return d && d.running ? d.running.id : null; };

export function modelFilesPage(focus = null) {
  setCrumb({ text: "Models" });
  const box = el("div", { class: "stack" });
  showView(box);
  let data = null;
  let error = null;
  let wasRunning = false;
  let queueRun = runningId();
  let reading = false;
  // Read the files again at every poll (2 s) while Strata downloads something, so the sizes grow, and once more when it ended
  let downloaded = false;
  const self = { update() {
    const now = runningId(), busy = now !== null || strataDownloads();
    if (!reading && (busy || downloaded || now !== queueRun)) { queueRun = now; load(); } else render();
    downloaded = busy;
  } };
  // The search field (user, 2026-12-30; as in the config lists): it looks through both lists, at the model's title and
  // family, the file names and the configs that use them. A group's title counts for its rows, so a model's shared files
  // show with it; groups without a hit are left out, folded ones show their hits (what is folded stays saved as it was).
  let query = "";
  let found = { shown: 0, all: 0 };   // rows of the card being built
  function searched(nodes, ...groupTexts) {
    const items = nodes.filter((n) => n.findBy !== undefined);
    const hits = query ? items.filter((n) => textMatches([n.findBy, ...groupTexts].filter(Boolean).join(" "), query)) : nodes;
    found.all += items.length;
    found.shown += query ? hits.length : items.length;
    return hits;
  }
  let marked = false;   // scrolled to the linked entry; it stays marked across the 2 s refresh for FOCUS_MS

  async function load() {
    reading = true;
    try { data = await api("/api/model-files"); error = null; } catch (e) { error = e.message; }
    reading = false;
    render();
    // when Strata's setup for a newer file has ended, the model list too
    const running = updateRunning();
    if (!running && wasRunning) await refreshModels();
    wasRunning = running;
  }

  const updateRunning = () => Boolean(data && data.update_run && data.update_run.running);
  const updatingNow = (entry) => updateRunning() && data.update_run.label === entry.name;
  // a download that stands still; the running update of a file of the same name has its bar instead
  const unfinished = (entry) => (entry.kind === "partial" || entry.unfinished) && !updatingNow(entry);

  /** Does the download queue's running entry write this one now? Its build's folder, or its file in a family's folder. */
  function loadingNow(entry) {
    const run = state.status && state.status.downloads.running;
    if (!run || run.kind !== "download") return false;
    const row = (state.models ? state.models.catalog.rows : []).find((r) => r.family === run.family && r.model === run.model);
    const [folder, file] = splitName(entry.name);
    if (!row || folder.toLowerCase() !== String(row.folder || "").toLowerCase()) return false;
    return !nativeKind(row) || [...(row.files || []), ...Object.values(row.option_files || {})].some((x) => x && x.name === file);
  }
  // a file the queue writes right now has no mark of its own: its model's row has the bar (user, 2026-12-30)
  const unfinishedBadge = (entries) => (entries.some((e) => unfinished(e) && !loadingNow(e)) ? badge("download not finished", "warn") : null);

  // The download queue at the models themselves, not at their files (user, 2026-12-30): a bar for the one that
  // downloads, "queued 2" for one that waits, also while none of its files is on the disk yet.
  const downloads = () => { const d = state.status && state.status.downloads;
    return d ? [d.running, ...d.waiting].filter((i) => i && i.kind === "download") : []; };
  const isOf = (item, row) => item.family === row.family && item.model === row.model;
  const itemOf = (row) => (row && downloads().find((i) => isOf(i, row))) || null;
  const isRunning = (item) => item.state !== "queued";
  function queueBadge(item) {
    if (!item) return null;
    const place = state.status.downloads.waiting.indexOf(item) + 1;
    return el("a", { href: "#/downloads", title: "Open the Downloads page" }, isRunning(item) ? badge("downloading", "acc") : badge(item.held ? heldText(item) : `queued ${place}`, "warn"));
  }
  function queueBar(item) {
    if (!item || !isRunning(item)) return null;
    const c = item.count && item.count.total_bytes ? { label: "All files", done: Math.min(item.count.bytes, item.count.total_bytes), total: item.count.total_bytes } : item.progress;
    if (!c || !c.total) return el("div", { class: "update-progress small muted" }, "Strata's setup is working…");
    return el("div", { class: "update-progress" },
      el("div", { class: "small muted" }, `${c.label}: ${(c.done / 1e9).toFixed(2)} of ${(c.total / 1e9).toFixed(2)} GB`),
      meter((100 * c.done) / c.total, `models:${item.id}:${c.label}`));
  }
  /** The catalog row of a build that has a folder of its own (Flash-Next, Qwen3.6, Ornith), by its entry's name. */
  const folderRow = (entry) => (state.models ? state.models.catalog.rows : []).find((r) => !nativeKind(r)
    && String(r.folder || "").toLowerCase() === entry.name.toLowerCase()) || null;
  /** The same for a queued one whose folder is not there yet. */
  const comingRow = (item, row) => findBy(el("div", { class: "row static", "data-key": `coming:${row.folder}` },
    el("div", { class: "grow" }, el("div", { class: "title mono" }, row.folder), el("div", { class: "sub" }, rowTitle(row)), queueBar(item)), queueBadge(item)),
    row.folder, rowTitle(row), row.family, row.model, item.label);
  /** Why the buttons are greyed, or "": a model is loaded, the folder is read-only, or Strata's setup is updating files. */
  function blockedText(readOnly = "") {
    const m = state.status && state.status.model;
    const busy = m && (m.active || m.busy || m.launch_running);
    return busy ? "Unload the model first." : readOnly || (updateRunning() || (state.status && state.status.downloads.running) ? "Strata is downloading model files." : "");
  }

  /** This file's update in the download queue: its place, or 0 when it is not waiting there. */
  const queuePlace = (entry) => (state.status ? state.status.downloads.waiting : []).findIndex((i) => i.kind === "update" && i.key === entry.path) + 1;

  /** The bar of the running update under its entry: Strata's figures ("x of y GB"), as for a download. */
  function updateProgress(entry) {
    const p = updatingNow(entry) ? data.update_run.progress : null;
    if (!p || !p.total) return null;
    return el("div", { class: "update-progress" },
      el("div", { class: "small muted" }, `${p.label}: ${(p.done / 1e9).toFixed(2)} of ${(p.total / 1e9).toFixed(2)} GB`),
      meter((100 * p.done) / p.total, `update:${entry.name}:${p.label}`));
  }

  /** The green update arrow of a file with a newer one at Strata (a spinning arrow while its setup runs, its place while it
   * waits in the download queue). A loaded model does not matter: the queue waits where it has to. */
  function updateButton(entry) {
    if (updatingNow(entry)) {
      return el("button", { class: "icon ok updating", title: UPDATING_TITLE, disabled: true }, el("span", { class: "spin" }, icon("busy")));
    }
    const place = queuePlace(entry);
    if (place) return el("a", { href: "#/downloads", title: "Open the Downloads page" }, badge(state.status.downloads.waiting[place - 1].held ? heldText(state.status.downloads.waiting[place - 1]) : `queued ${place}`, "warn"));
    return el("button", { class: "icon ok", title: "Update: download the newer file", onclick: () => update(entry) }, icon("download"));
  }

  async function update(entry) {
    const u = entry.update;
    const text = u.tier
      ? `${u.strata}\n\n${u.supervisor}\n\nUpdate ${u.family} ${u.model} to the v3 file now? Strata updates its Qwen4 engine first `
        + `when needed, downloads v3 next to ${entry.name}, checks it and puts it in place; the v2 file is deleted last.`
      : u.revision ? `${u.supervisor}\n\nUpdate ${u.family} ${u.model} now?`
      : `${u.strata}\n\n${u.supervisor}\n\nRun Strata's setup for ${u.family} ${u.model} now? It downloads the newer `
        + `file; ${entry.name} stays until you delete it.`;
    if (!confirm(text + loadedNote(u.waits))) return;
    try {
      const r = await api("/api/model-files/update", { path: entry.path });
      await refresh();
      await load();
      if (r.no_room) alert(`Strata Supervisor info: ${r.no_room}.\n\nThe update waits in the download queue, paused. Free some space, then continue it there.`);
    } catch (e) { alert(e.message); }
  }

  async function remove(entry, list) {
    const pack = entry.pack ? ` and its prepared data ${entry.pack} (${gib((entry.pack_bytes || 0) / GIB)})` : "";
    const what = entry.kind === "link" ? `the link ${entry.path} (the files it points to stay)` : `${entry.path} (${gib(entry.size_bytes / GIB)})${pack}`;
    const users = configs().filter((c) => c.config && usesEntry(c.config, entry, list)).map((c) => c.name);
    const note = users.length ? `\n\nUsed by: ${users.join(", ")}. `
      + (list === "strata" ? "Strata downloads it again at their next load." : "Their next load fails until the folder is back.") : "";
    if (!confirm(`Delete ${what}?\n\nThis cannot be undone.${note}`)) return;
    try {
      const r = await api("/api/model-files/delete", { path: entry.path });
      await refreshModels();
      await load();
      if (r.freed_bytes) addNote(`Deleted ${r.deleted}, ${gib(r.freed_bytes / GIB)} freed.`);
    } catch (e) { alert(e.message); }
  }

  async function removeBuild(row, own, used) {
    const list = own.map((e) => `${e.path} (${gib(e.size_bytes / GIB)})`).join("\n");
    const note = used.length ? `\n\nUsed by: ${used.join(", ")}. Strata downloads it again at their next load.` : "";
    if (!confirm(`Delete ${rowTitle(row)}?\n\n${list}\n\nThe files the builds share stay. This cannot be undone.${note}`)) return;
    let freed = 0;
    try {
      for (const e of own) freed += (await api("/api/model-files/delete", { path: e.path })).freed_bytes || 0;
    } catch (e) { alert(e.message); }
    await refreshModels();
    await load();
    if (freed) addNote(`Deleted ${rowTitle(row)}, ${gib(freed / GIB)} freed.`);
  }

  function usesEntry(cfg, entry, list) {
    if (entry.kind === "partial") return false;  // a download that has not finished is used by nothing yet
    if (list === "own") return cfg.model_path === entry.path;
    const row = catalogRow(cfg);
    if (cfg.model_path || !row) return false;
    if (nativeKind(row) && Array.isArray(row.files)) return usesNativeFile(cfg, row, entry);
    return String(row.folder || "").toLowerCase() === entry.name.toLowerCase();
  }

  // One folder per family, listed file by file ("hy4-flash/Hy4-Flash-SQ-64.strata"); Hy4-Flash's Engram file is shared.
  function usesNativeFile(cfg, row, entry) {
    const [folder, file] = splitName(entry.name);
    if (!folder || !file || folder.toLowerCase() !== String(row.folder || "").toLowerCase()) return false;
    // Qwen4's .strata build converted for Strata's main engine (probe field main_made, "main/compact")
    if (row.native === "qwen4" && row.main_made && file === row.main_made) return true;
    // a folder every build of the family uses (NemoChonk's tokenizer/, probe field shared_dirs, Strata 0.2.35)
    if ((row.shared_dirs || []).includes(file)) return true;
    // NemoChonk's DMTP5 drafter on disk: setup wrote it into the run config, so every config but off uses it (Strata
    // 0.2.36 also drafts by default; a card that does not draft with it ignores it: probe field dmtp5_possible)
    const dmtp5 = row.native === "nemochonk" && row.option_files && row.option_files.dmtp5;
    if (dmtp5 && file === dmtp5.name) return cfg.mtp !== "off" && row.dmtp5_possible !== false;
    // Muse-Glimmer's DFlash-2 drafter: setup wrote it into the build's run config, so every config but off uses it
    const dflash = row.native === "glimmer" && row.option_files && row.option_files.dflash;
    if (dflash && file === dflash.name) return cfg.mtp !== "off";
    const wanted = (name) => cfg.vision !== "off" || !isPictureFile(name);
    // Qwen4-35B-A3B (qwen4_family.files_of): the PLE table is Q4 or Q8_0 (Strata picks Q8_0 itself when the RAM holds
    // it), and the Loop file is there only with Loop on.
    // Its GGUF builds (Unsloth's UD-*, ISTA-DASLab's GSQ-RCO-*): setup makes files beside the download, named by
    // Strata (probe field gguf_made): the build's trunk view, the expert profile and the draft layer folder
    // (mtp-rt/ for the Unsloth builds, mtp-rt-blk40/ for the GSQ-RCO builds, Strata 0.2.29).
    const made = row.native === "qwen4" ? row.gguf_made : null;
    if (made) {
      if (file === made.trunk || file === made.profile) return true;
      if (file === made.mtp_rt) return cfg.mtp !== "off";
      // Strata 0.2.32: the full-precision PLE table in place of the build's own (probe field option_files)
      const bf16 = row.option_files && row.option_files.bf16;
      if (bf16 && file === bf16.name) return cfg.ple === "bf16";
      if (bf16 && file === bf16.replaces && cfg.ple === "bf16") return false;
    }
    if (row.native === "qwen4" && !made) {
      if (/-PLE-Q8_0\.gguf$/.test(file)) return cfg.ple !== "q4";
      if (/-PLE-Q4\.gguf$/.test(file)) return cfg.ple !== "q8";
      if (/-Loop\.safetensors$/.test(file)) return cfg.loop === "on";
    }
    if (row.files.some((x) => x.name === file && wanted(x.name))) return true;
    // A name an older Strata wrote (Inkling-2-Mini 0.2.22: picture reader, SQ-20; Hy4.1-Flash 0.2.43: picture reader): Strata still runs it, but only
    // while the file of the current name is not there (inkling_family.VISION_FILES, model_file_in).
    if (!(row.old_files || []).includes(file) || !wanted(file)) return false;
    const onDisk = new Set((data ? data.strata : []).filter((e) => e.kind !== "partial").map((e) => e.name));
    const sameRole = (name) => isPictureFile(name) === isPictureFile(file) && !/^dflash2\./.test(name);
    return !row.files.some((x) => sameRole(x.name) && onDisk.has(`${folder}/${x.name}`));
  }

  // Drafter files Strata no longer uses (Inkling-2-Mini 0.2.23: DSpark and mtp.safetensors gave way to DFlash 2).
  function retiredFile(entry) {
    const [folder, file] = splitName(entry.name);
    return Boolean(file) && (state.models ? state.models.catalog.rows : []).some((r) =>
      String(r.folder || "").toLowerCase() === folder.toLowerCase() && (r.retired_files || []).includes(file));
  }

  function rows(entries, list, emptyText) {
    if (!entries.length) return [el("div", { class: "empty" }, emptyText)];
    const readOnly = list === "own" && data && !data.own_writable;
    return entries.map((e) => {
      const used = configs().filter((c) => c.config && usesEntry(c.config, e, list)).map((c) => c.name);
      const blocked = blockedText(readOnly ? `${data.own_dir} is mounted read-only.` : "");
      const model = list === "strata" ? folderRow(e) : null, item = itemOf(model);
      return findBy(el("div", { class: "row static", "data-entry": e.name, "data-key": `${list}:${e.name}` },
        el("div", { class: "grow" },
          el("div", { class: "title mono" }, e.name),
          el("div", { class: "sub mono" }, e.path, e.kind === "link" ? ` → ${e.link_target}` : "", e.pack ? ` + ${e.pack}` : ""),
          // A file an older Strata wrote that a build still uses: Strata's own words, then what the button does.
          e.update ? updateInfo(e) : null,
          e.update ? updateProgress(e) : null, queueBar(item)),
        used.length ? badge(`used by ${used.join(", ")}`, "acc plain") : null,
        !used.length && list === "strata" && retiredFile(e) ? badge("old drafter, not used since Strata 0.2.23", "warn") : null,
        queueBadge(item) || unfinishedBadge([e]),
        e.hard_linked ? badge("hard-linked", "warn") : null,
        e.kind === "link" ? badge("link", "warn") : null,
        badge(gib((e.size_bytes + (e.pack_bytes || 0)) / GIB), "plain"),
        e.update ? updateButton(e) : null,
        el("button", { class: "icon danger", title: blocked || "Delete", disabled: Boolean(blocked), onclick: () => remove(e, list) }, icon("trash"))),
        e.name, e.pack, model ? rowTitle(model) : null, model ? model.family : null, ...used);
    });
  }

  // Families with an engine of their own keep every build in one folder (inkling-2-mini/, hy4-flash/). There the page
  // shows a heading per family, as the dashboard's model groups (user, 2026-12-15): one row per build (its own file:
  // the one with the version in its name, also under an older name), then the files the builds share (picture reader,
  // drafter, Engram file, tokenizer, old files), each with its own actions (user, 2026-12-04). Other folders and loose
  // files follow under "Other models", one row each. A heading folds its group (kept per browser).
  function strataRows() {
    const entries = data.strata;
    const nativeRows = (state.models ? state.models.catalog.rows : []).filter((r) => nativeKind(r));
    const out = [];
    const done = new Set();
    const folded = foldedGroups();
    const parkedShown = new Set();
    let grouped = false;   // grouped: there is a group, also when the search hides it
    const parkedNode = (p) => findBy(parkedRow(p, load, blockedText()), "Parked conversations", p.name);
    const queued = nativeRows.filter(itemOf);   // a family's first download: its folder is not there yet
    const folders = [...new Set(entries.filter((e) => e.name.includes("/")).map((e) => splitName(e.name)[0]))];
    for (const r of queued) if (!folders.some((f) => f.toLowerCase() === String(r.folder).toLowerCase())) folders.push(String(r.folder));
    for (const folder of folders) {
      const inFolder = entries.filter((e) => splitName(e.name)[0] === folder);
      const builds = nativeRows.filter((r) => String(r.folder || "").toLowerCase() === folder.toLowerCase());
      if (!builds.length) continue;
      const listedBy = filesListedBy(builds);
      const body = [];
      for (const row of builds) {
        const names = [...(row.files || []).map((x) => x.name), ...(row.old_files || [])]
          .filter((n) => (namesBuild(n, row) || (row.build_files || []).includes(n)) && listedBy.get(n) === 1);
        // Qwen4-35B-A3B's GGUF builds: setup makes the build's trunk view beside the download (trunk40.gguf for
        // UD-Q4_K_XL, trunk40-<build>.gguf for the others), so it goes with the build; the expert profile and the
        // draft layer folder are used by several builds and stay shared.
        if (row.native === "qwen4" && row.gguf_made) names.push(row.gguf_made.trunk);
        // its .strata builds: the folder setup converts them into for Strata's main engine (main/<build>, 0.2.32/0.2.33)
        if (row.native === "qwen4" && row.main_made) names.push(row.main_made);
        const own = inFolder.filter((e) => !done.has(e) && names.includes(splitName(e.name)[1]));
        if (!own.length && !itemOf(row)) continue;
        own.forEach((e) => done.add(e));
        body.push(buildRow(row, own));
      }
      const shared = inFolder.filter((e) => !done.has(e));
      shared.forEach((e) => done.add(e));
      if (shared.length) body.push(...rows(shared, "strata", ""));
      for (const p of data.parked) if (p.family === folder.toLowerCase()) { body.push(parkedNode(p)); parkedShown.add(p.family); }
      grouped = true;
      out.push(...group(folder, groupOf(builds[0]).title, `${folder}/`, inFolder, body, folded, builds.map(itemOf)));
    }
    for (const p of data.parked) if (!parkedShown.has(p.family)) { grouped = true; out.push(...searched([parkedNode(p)])); }   // the model is deleted, its conversations are still there
    const rest = entries.filter((e) => !done.has(e));
    const others = (state.models ? state.models.catalog.rows : []).filter((r) => !nativeKind(r) && itemOf(r));
    const coming = others.filter((r) => !rest.some((e) => folderRow(e) === r)).map((r) => comingRow(itemOf(r), r));
    if (!grouped) return searched(rest.length || !coming.length ? [...rows(rest, "strata", "Strata has not downloaded a model yet."), ...coming] : coming);
    if (rest.length || coming.length) {
      out.push(...group("\u0000other", "Other models", null, rest, [...(rest.length ? rows(rest, "strata", "") : []), ...coming], folded, others.map(itemOf)));
    }
    return out;
  }

  // A group: its heading (caret, title, folder, total size) and, unless folded, its rows. The entry a dashboard link
  // points to keeps its group open.
  function group(key, title, sub, entries, body, folded, items = []) {
    const hits = searched(body, title, sub);
    if (query && !hits.length) return [];
    const isFolded = !query && folded.has(key) && !(focus && entries.some((e) => e.name === focus));
    shownGroups.push(key);
    const ofQueued = (state.models ? state.models.catalog.rows : []).filter((r) => nativeKind(r) && itemOf(r)).flatMap(ownFileNames);
    return [
      el("div", { ...(query ? { class: "group-head open static" }
        : { class: "group-head" + (isFolded ? "" : " open"), onclick: () => toggleGroup(key), title: isFolded ? "Show its files" : "Hide its files" }),
        "data-key": `head:${key}` },
        el("span", { class: "caret" }, icon("caret")),
        el("div", { class: "grow head-name" }, el("span", {}, title), sub ? el("span", { class: "mono muted" }, sub) : null),
        entries.some((e) => updatingNow(e)) ? badge(updateLabel(true), "ok")
          : entries.some((e) => e.update) ? badge(updateLabel(false), "ok") : null,
        queueBadge(items.find((i) => i && isRunning(i)) || items.find(Boolean)),
        unfinishedBadge(entries.filter((e) => !itemOf(folderRow(e)) && !ofQueued.includes(splitName(e.name)[1]))),
        badge(gib(sizeOf(entries) / GIB), "plain")),
      ...(isFolded ? [] : hits)];
  }

  // Folded groups, kept per browser (user, 2026-12-15; as on the dashboard): all unfolded at first.
  function foldedGroups() {
    try { return new Set(JSON.parse(localStorage.getItem("models-folded") || "[]")); } catch (e) { return new Set(); }
  }
  function saveFolded(folded) {
    try { localStorage.setItem("models-folded", JSON.stringify([...folded])); } catch (e) { /* private mode */ }
    render();
  }
  function toggleGroup(key) {
    const folded = foldedGroups();
    if (folded.has(key)) folded.delete(key); else folded.add(key);
    saveFolded(folded);
  }
  let shownGroups = [];   // the groups of the last render, for "Collapse all"

  // A file more than one build downloads is shared, even with a build's name in it: Qwen4's Unsloth GGUF builds all use
  // the shard "…-UD-Q4_K_XL-00002-of-00002.gguf" (qwen4_family.gguf_files_of), so it must not become the UD-Q4_K_XL row
  // (shown though that build is not there, and its delete would break the others).
  function filesListedBy(builds) {
    const listedBy = new Map();
    for (const row of builds) {
      for (const n of new Set([...(row.files || []).map((x) => x.name), ...(row.old_files || [])])) listedBy.set(n, (listedBy.get(n) || 0) + 1);
    }
    return listedBy;
  }

  function buildRow(row, own) {
    const used = configs().filter((c) => c.config && !c.config.model_path && catalogRow(c.config) === row).map((c) => c.name);
    const upd = own.find((e) => e.update);
    const item = itemOf(row);
    const blocked = blockedText();
    return findBy(el("div", { class: "row static", "data-entry": own.map((e) => e.name).join("\n"), "data-key": `build:${row.family}/${row.model}` },
      el("div", { class: "grow" },
        el("div", { class: "title" }, rowTitle(row)),
        el("div", { class: "sub mono" }, own.map((e) => splitName(e.name)[1]).join(", ")),
        queueBar(item),
        upd ? updateInfo(upd) : null,
        upd ? updateProgress(upd) : null),
      queueBadge(item) || unfinishedBadge(own),
      offeredBadge(row),
      used.length ? badge(`used by ${used.join(", ")}`, "acc plain") : null,
      own.length ? badge(gib(sizeOf(own) / GIB), "plain") : null,
      upd ? updateButton(upd) : null,
      own.length ? el("button", { class: "icon danger", title: blocked || "Delete this build's files", disabled: Boolean(blocked),
        onclick: () => removeBuild(row, own, used) }, icon("trash")) : null),
      rowTitle(row), row.family, row.model, ...own.map((e) => e.name), ...used, item ? item.label : null);
  }

  function render() {
    if (error || !data) { patch(box, el("section", { class: "card" }, el("div", { class: "empty" }, error || "Loading…"))); return; }
    shownGroups = [];
    // while searching the count, "(3 of 17)", behind the field, and a line in a list without a hit
    const counted = (build) => {
      found = { shown: 0, all: 0 };
      const nodes = build();
      return { count: query ? el("span", { class: "count" }, `(${found.shown} of ${found.all})`) : null,
        nodes: query && !nodes.length ? [el("div", { class: "empty" }, `Nothing here matches “${query}”.`)] : nodes };
    };
    const strata = counted(strataRows);
    const own = counted(() => searched(rows(data.own, "own", data.own_exists ? "No folders in /models." : "Nothing is mounted at /models.")));
    const search = searchField((q) => { query = q; render(); }, "Search model, file or config");
    search.value = query;   // for a field that is new on the page (after an error); the one that is there keeps its text
    const fold = shownGroups.length && !query ? [
      el("button", { class: "link", type: "button", onclick: () => saveFolded(new Set(shownGroups)) }, "Collapse all"),
      el("span", { class: "muted" }, " · "),
      el("button", { class: "link", type: "button", onclick: () => saveFolded(new Set()) }, "Expand all"),
      el("span", { class: "muted" }, " · ")] : [];
    patch(box,
      el("section", { class: "card" }, cardHead({ title: "Strata models", extra: [search, strata.count], hint: [...fold, data.strata_dir] }),
        el("div", { class: "rows" }, ...strata.nodes)),
      el("section", { class: "card" }, cardHead({ title: "Own GGUF files", extra: [own.count], hint: data.own_dir }),
        el("div", { class: "rows" }, ...own.nodes)));
    markFocus();
  }

  // The entry named in the link: open its shared-files group, scroll it into view (once) and mark it for a while.
  function markFocus() {
    if (!focus) return;
    const target = [...box.querySelectorAll("[data-entry]")].find((n) => n.dataset.entry.split("\n").includes(focus));
    if (!target) return;
    target.classList.add("focused");
    if (marked) return;
    marked = true;
    target.scrollIntoView({ block: "center" });
    history.replaceState(null, "", "#/models");   // without a new route: a reload later does not mark it again
    setTimeout(() => { focus = null; if (state.view === self) render(); }, FOCUS_MS);
  }

  load();
  return self;
}
