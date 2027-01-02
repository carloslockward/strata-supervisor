// The Downloads page: what Strata downloads now, the queue behind it (move, remove, pause) and how the last ones ended.
// Everything it shows is in /api/status (web/downloads.py), so it follows the page's 2 s poll.
import { state, refresh } from "../state.js";
import { api, refreshModels } from "../api.js";
import { ask, el, icon, badge, banner, cardHead, patch } from "../dom.js";
import { rowTitle } from "../catalog.js";
import { canDownload, downloadState, heldText, loadedNote, queueProgress } from "../model-state.js";
import { setCrumb, showView } from "../shell.js";

const gb = (bytes, digits = 1) => `${(bytes / 1e9).toFixed(digits)} GB`;

/** One of the queue's actions; the page follows at once. */
export async function queueAction(action, body = {}) {
  try { await api(`/api/downloads/${action}`, body); await refresh(); } catch (e) { alert(e.message); }
}

const rowOf = (item) => (state.models ? state.models.catalog.rows : []).find((r) => r.family === item.family && r.model === item.model);
const titleOfItem = (item) => { const row = rowOf(item); return row ? rowTitle(row) : `${item.family} ${item.model}`; };
const kindBadge = (item) => badge(item.kind === "update" ? "update" : "download", item.kind === "update" ? "acc" : "plain");

export function downloadsPage() {
  setCrumb({ text: "Downloads" });
  const box = el("div", { class: "stack" });
  showView(box);
  let dragged = null;   // the id of the entry being dragged

  /** Name, and below it the config it is for, or the old file an update replaces. */
  const about = (item, ...more) => el("div", { class: "grow" },
    el("div", { class: "title" }, titleOfItem(item)),
    el("div", { class: "sub" }, item.kind === "download"
      ? ["for ", el("a", { href: `#/configs/${item.label}`, class: "mono" }, item.label)]
      : el("a", { href: `#/models/${encodeURIComponent(item.label)}`, class: "mono" }, item.label)), ...more);

  function runningCard(d) {
    const item = d.running;
    if (!item) {
      return el("section", { class: "card" }, cardHead({ title: "Now" }),
        el("div", { class: "empty" }, d.paused ? "The queue is paused." : d.waiting.length ? "Nothing can start right now." : "Nothing is downloading."));
    }
    const cancelling = item.state === "cancelling", pausing = item.state === "pausing";
    const next = d.waiting.some((i) => !i.held && !i.blocked);
    return el("section", { class: "card" },
      cardHead({ title: "Now" }),
      el("div", { class: "rows" }, el("div", { class: "row static", "data-key": `run:${item.id}` },
        about(item, el("div", { class: "queue-progress" }, queueProgress(item, "queue"))),
        kindBadge(item),
        el("button", { disabled: cancelling || pausing, title: `Pause this one${next ? " and start the next in the queue" : ""}; it goes on later where it stopped`,
          onclick: () => queueAction("hold", { id: item.id, held: true }) }, icon("pause"), pausing ? "Pausing…" : "Pause"),
        el("button", { class: "danger", disabled: cancelling, onclick: () => giveUp("cancel", item, d) }, icon("stop"), cancelling ? "Cancelling…" : "Cancel"))));
  }

  /** Cancel the running entry, or take a begun one off the queue: does what is downloaded stay (user, 2026-12-30)? */
  async function giveUp(action, item, d) {
    const rest = action === "cancel" && d.waiting.some((i) => !i.held)
      ? ["The waiting ones are paused then, so nothing else starts until you continue them."] : [];
    const old = item.kind === "update" ? " The file you have now stays in any case." : " Files other models use stay in any case.";
    const answer = await ask(`${action === "cancel" ? "Cancel" : "Remove"} the ${item.kind} of ${titleOfItem(item)}?`,
      [`Part of it is downloaded already. Keep it, and the next try goes on there, or delete it to free the space?${old}`, ...rest],
      [["keep", "Keep it", "primary"], ["delete", "Delete it", "danger"], [null, action === "cancel" ? "Go on downloading" : "Leave it in the queue"]]);
    if (answer) queueAction(action, { id: item.id, discard: answer === "delete" });
  }

  const clearMarks = () => box.querySelectorAll(".drop-before").forEach((n) => n.classList.remove("drop-before"));

  function waitingRow(item, i, list) {
    const move = (before) => queueAction("move", { id: item.id, before });
    const after = list[i + 2];
    return el("div", { class: "row static queue-row", "data-key": `wait:${item.id}`, draggable: "true",
      ondragstart: (e) => {
        dragged = item.id;
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", item.label);
        e.currentTarget.classList.add("dragging");
      },
      ondragend: (e) => { dragged = null; e.currentTarget.classList.remove("dragging"); clearMarks(); },
      ondragover: (e) => {
        if (dragged === null) return;
        e.preventDefault();
        clearMarks();
        if (dragged !== item.id) e.currentTarget.classList.add("drop-before");
      },
      ondrop: (e) => { e.preventDefault(); clearMarks(); if (dragged !== null && dragged !== item.id) queueAction("move", { id: dragged, before: item.id }); } },
    el("span", { class: "grip muted", title: "Drag to move" }, icon("grip")),
    el("span", { class: "num" }, String(i + 1)),
    about(item, item.no_room ? el("div", { class: "small error-text" }, `Strata Supervisor info: ${item.no_room}`) : null),
    item.held ? badge(heldText(item), item.no_room ? "bad" : "warn") : null,
    item.blocked ? badge(item.blocked, "warn plain") : null,
    item.bytes ? badge(gb(item.bytes), "plain") : null,
    kindBadge(item),
    item.held ? el("button", { class: "icon ok", title: "Continue: it takes its turn in the queue again", onclick: () => queueAction("hold", { id: item.id, held: false }) }, icon("play")) : null,
    el("button", { class: "icon", title: "Move up", disabled: i === 0, onclick: () => move(list[i - 1].id) }, icon("up")),
    el("button", { class: "icon", title: "Move down", disabled: i === list.length - 1, onclick: () => move(after ? after.id : null) }, icon("down")),
    el("button", { class: "icon danger", title: "Remove from the queue",
      onclick: () => (item.begun ? giveUp("remove", item) : queueAction("remove", { id: item.id })) }, icon("close")));
  }

  function waitingCard(d) {
    const list = d.waiting;
    const total = list.reduce((n, i) => n + (i.bytes || 0), 0);
    const short = typeof d.free_bytes === "number" && total > d.free_bytes;
    // the last drop target: behind the last entry
    const end = list.length > 1 ? el("div", { class: "row static queue-end", "data-key": "end",
      ondragover: (e) => { if (dragged === null) return; e.preventDefault(); clearMarks(); e.currentTarget.classList.add("drop-before"); },
      ondrop: (e) => { e.preventDefault(); clearMarks(); if (dragged !== null) queueAction("move", { id: dragged, before: null }); } }) : null;
    return el("section", { class: "card" },
      cardHead({ title: "Queue", extra: [
        el("span", { class: "count" }, `(${list.length})`), el("div", { class: "grow" }),
        ...(d.running || list.length ? [
          el("button", { title: "Pause everything: the running download goes to place 1, the order stays",
            disabled: !(d.running && d.running.state === "running") && list.every((i) => i.held),
            onclick: () => queueAction("pause", { paused: true }) }, icon("pause"), "Pause queue"),
          el("button", { title: "Continue everything, from the top", disabled: !list.some((i) => i.held) && !(d.running && d.running.state === "pausing"),
            onclick: () => queueAction("pause", { paused: false }) }, icon("play"), "Continue queue")] : [])] }),
      el("div", { class: "rows" },
        short ? el("div", { class: "row static", "data-key": "short" }, banner("warn grow",
          `The queue still needs about ${gb(total)}, but only ${gb(d.free_bytes)} are free on the data disk.`)) : null,
        ...(list.length ? list.map(waitingRow) : [el("div", { class: "empty" },
          "The queue is empty. Add a model with the download button of its config, or an update with the green arrow on the Models page.")]),
        end));
  }

  const ENDS = { done: ["done", "ok"], failed: ["failed", "bad"], cancelled: ["cancelled", ""] };
  function finishedCard(d) {
    if (!d.finished.length) return null;
    return el("section", { class: "card" },
      cardHead({ title: "Finished", extra: [el("div", { class: "grow" }), el("button", { onclick: () => queueAction("clear") }, "Clear list")] }),
      el("div", { class: "rows" }, ...d.finished.map((item) => el("div", { class: "row static", "data-key": `end:${item.id}` },
        about(item, item.error ? el("div", { class: "small error-text" }, item.error) : null,
          item.freed !== null ? el("div", { class: "small muted" }, `What was downloaded is deleted: ${gb(item.freed)} freed.`) : null),
        el("span", { class: "small muted" }, new Date(item.ended * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })),
        kindBadge(item), badge(...ENDS[item.state]),
        item.state === "done" ? null : el("button", { title: "Put it in the queue again", onclick: () => queueAction("retry", { id: item.id }) }, icon("busy"), "Try again"),
        el("button", { class: "icon", title: "Remove from this list", onclick: () => queueAction("remove", { id: item.id }) }, icon("close"))))));
  }

  function update() {
    const d = state.status && state.status.downloads;
    if (!d) { patch(box, el("section", { class: "card" }, el("div", { class: "empty" }, "Loading…"))); return; }
    patch(box, runningCard(d), waitingCard(d), finishedCard(d));
  }
  update();
  return { update };
}

/** The download button of a config whose model is not (all) on the disk; its place in the queue once it is in there.
 * Null when nothing is missing. */
export function downloadButton(name, withText) {
  const place = downloadState(name);
  if (place) {
    return el("a", { href: "#/downloads", title: "Open the Downloads page", onclick: (e) => e.stopPropagation() }, badge(place, "warn"));
  }
  if (!canDownload(name)) return null;
  return el("button", { class: withText ? "big" : "icon ok", title: "Download the model without loading it",
    onclick: (e) => { e.stopPropagation(); addDownload(name); } }, icon("download"), withText ? "Download" : null);
}

async function addDownload(name) {
  await refreshModels();   // what is missing and what is free, as it is now
  const entry = state.models.configs.find((c) => c.name === name);
  if (!entry || !entry.download) { await refresh(); return; }
  const size = entry.download.bytes ? `, ${gb(entry.download.bytes)}` : "";
  const d = state.status && state.status.downloads;
  const queued = d && (d.held_back || d.running || d.waiting.some((i) => !i.blocked && !i.held) || state.status.model.launch_running || state.status.model.busy);
  const when = queued ? "It goes to the end of the download queue." : "It starts at once.";
  const row = rowOf(entry.config);
  if (!confirm(`Download ${row ? rowTitle(row) : name}${size}?\n\n${entry.download.no_room
    ? `WARNING: ${entry.download.no_room}.\n\nIt is not started: it waits in the queue, paused, until you have freed some space and continue it.`
    : `${when} The model is not loaded afterwards.${loadedNote()}`}`)) return;
  await queueAction("add", { config: name });
  await refreshModels();
}
