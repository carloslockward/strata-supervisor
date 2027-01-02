// DOM helpers and the shared building blocks (DESIGN.md, section 5: shared classes, no per-page styles).
// Text from the server always goes in through textContent; innerHTML is only used for the constant icons below.

export const $ = (id) => document.getElementById(id);
export const go = (hash) => { location.hash = hash; };

export const ICONS = {
  dashboard: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="3" width="8" height="10" rx="1.5"/><rect x="13" y="3" width="8" height="6" rx="1.5"/><rect x="3" y="15" width="8" height="6" rx="1.5"/><rect x="13" y="11" width="8" height="10" rx="1.5"/></svg>',
  models: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 3 4 7.5v9L12 21l8-4.5v-9z"/><path d="M4 7.5 12 12l8-4.5M12 12v9"/></svg>',
  logs: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M6 3h9l4 4v14H6z"/><path d="M9 11h7M9 15h7M9 7h3"/></svg>',
  chip: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="6" y="6" width="12" height="12" rx="1.5"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/></svg>',
  theme: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 0 0 16z" fill="currentColor"/></svg>',
  sidebar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>',
  play: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M7 4.5v15l12-7.5z"/></svg>',
  stop: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="6" y="6" width="12" height="12" rx="1.5"/></svg>',
  open: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 5v14M5 12h14"/></svg>',
  edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13 7 4 4"/></svg>',
  // a round arrow that turns, green, while Strata's setup downloads a newer file (style.css, .spin)
  busy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 4v5h-5"/></svg>',
  download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path class="arrow" d="M12 4v11M7 10l5 5 5-5"/><path d="M5 20h14"/></svg>',
  up: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 19V5M6 11l6-6 6 6"/></svg>',
  down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 5v14M6 13l6 6 6-6"/></svg>',
  pause: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M8 5v14M16 5v14"/></svg>',
  grip: '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="9" cy="6" r="1.5"/><circle cx="15" cy="6" r="1.5"/><circle cx="9" cy="12" r="1.5"/><circle cx="15" cy="12" r="1.5"/><circle cx="9" cy="18" r="1.5"/><circle cx="15" cy="18" r="1.5"/></svg>',
  trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
  chat: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 5h16v11H9l-5 4z"/></svg>',
  image: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m21 16-5-5-8 8"/></svg>',
  disk: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 14h18"/><circle cx="17" cy="16.5" r="0.8" fill="currentColor"/></svg>',
  gear: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M10.5 5.6L10.6 2.8L13.4 2.8L13.5 5.6L15.5 6.4L17.5 4.5L19.5 6.5L17.6 8.5L18.4 10.5L21.2 10.6L21.2 13.4L18.4 13.5L17.6 15.5L19.5 17.5L17.5 19.5L15.5 17.6L13.5 18.4L13.4 21.2L10.6 21.2L10.5 18.4L8.5 17.6L6.5 19.5L4.5 17.5L6.4 15.5L5.6 13.5L2.8 13.4L2.8 10.6L5.6 10.5L6.4 8.5L4.5 6.5L6.5 4.5L8.5 6.4z"/><circle cx="12" cy="12" r="2.8"/></svg>',
  caret: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 6 6 6-6 6"/></svg>',
  close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6 6 18"/></svg>',
};

// Handlers given to el() ("onclick", ...) are kept in node.__on and called through one listener per event type, so
// patch() can hand an element on the page the handlers of its newer copy (they see the newer data).
function onEvent(e) {
  const fn = this.__on && this.__on[e.type];
  return fn ? fn.call(this, e) : undefined;
}
function setHandler(node, type, fn) {
  if (!node.__on) node.__on = {};
  if (!(type in node.__on)) node.addEventListener(type, onEvent);
  node.__on[type] = fn;
}

/** "Strata info: text" in two parts: who says it and the rest; null for a text without a sender (core/messages.py). */
export function senderOf(text) {
  const m = /^(Strata (?:Supervisor )?(?:info|warning|error):)(\s[\s\S]*)?$/.exec(text);
  return m ? [m[1], m[2] || ""] : null;
}

/** A text as a node, its sender in italics (user, 2026-12-29). One node, so a flex or grid parent sees one item. */
export function textNode(text) {
  const parts = senderOf(text);
  if (!parts) return document.createTextNode(text);
  const node = document.createElement("span"), sender = document.createElement("em");
  sender.textContent = parts[0];
  node.append(sender, parts[1]);
  return node;
}

/** A question with more than two answers, in a dialog. `answers`: [value, label, class]; resolves to the value, or null
 * when it is closed (Esc, a click beside it). The first answer has the focus. */
export function ask(title, texts, answers) {
  return new Promise((resolve) => {
    let picked = null;
    const dialog = el("dialog", { class: "ask" });
    dialog.append(el("h2", {}, title), ...texts.map((t) => el("p", {}, t)),
      el("div", { class: "ask-foot" }, ...answers.map(([value, label, cls]) =>
        el("button", { type: "button", class: cls || "", onclick: () => { picked = value; dialog.close(); } }, label))));
    dialog.addEventListener("close", () => { dialog.remove(); resolve(picked); });
    dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
    document.body.append(dialog);
    dialog.showModal();
  });
}

const PLAIN_TEXT_TAGS = ["option", "textarea", "pre", "title"];   // no elements inside, or text to copy (Logs page)

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) setHandler(node, k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v === true ? "" : v);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : PLAIN_TEXT_TAGS.includes(tag) ? document.createTextNode(String(child)) : textNode(String(child)));
  }
  return node;
}

// ---- patch: bring what is on the page up to date with a newly built copy, changing only what differs
//
// The pages build their content from the data on every poll. Putting those new elements in place of the old ones made
// every button a new one each poll: a click whose press and release fell on two different elements was lost (user,
// 2026-12-16). patch() keeps the elements on the page and changes only text, attributes and classes that differ; a
// part that is the same is not touched at all. Children are matched by data-key where a list sets one (rows of
// configs, files, cards), else by their place. Left alone on purpose: what the person changed (the value of a field,
// an open <details>) and the classes set while dragging or for a short mark (TRANSIENT).

const TRANSIENT = ["dragging", "drop-here", "drop-before", "focused"];
const keyOf = (n) => (n.nodeType === 1 && n.hasAttribute("data-key") ? n.getAttribute("data-key") : null);
const sameKind = (a, b) => a.nodeType === b.nodeType && (a.nodeType !== 1 || (a.tagName === b.tagName && a.namespaceURI === b.namespaceURI));

function patchAttributes(old, now) {
  for (const a of [...old.attributes]) {
    if (now.hasAttribute(a.name)) continue;
    if (a.name === "open" && old.tagName === "DETAILS") continue;   // opened or closed by the person
    old.removeAttribute(a.name);
  }
  for (const a of [...now.attributes]) {
    let v = a.value;
    if (a.name === "class") v = [v, ...TRANSIENT.filter((c) => old.classList.contains(c) && !now.classList.contains(c))].filter(Boolean).join(" ");
    if (old.getAttribute(a.name) !== v) old.setAttribute(a.name, v);
  }
  // A bar (meter()) glides from where it stands to its new width: set the width it should reach last.
  const to = now.getAttribute("data-to");
  if (to !== null) {
    old.style.width = `${to}%`;
    const key = now.getAttribute("data-bar");
    if (key !== null) lastBar.set(key, { fill: old, target: Number(to) });
  }
}

function patchNode(old, now) {
  if (old.nodeType !== 1) {
    if (old.nodeValue !== now.nodeValue) old.nodeValue = now.nodeValue;
    return;
  }
  patchAttributes(old, now);
  if (now.__on) for (const [type, fn] of Object.entries(now.__on)) setHandler(old, type, fn);
  if (old.__on) for (const type of Object.keys(old.__on)) if (!now.__on || !(type in now.__on)) old.__on[type] = null;
  patchList(old, [...now.childNodes]);
}

function patchList(parent, wanted) {
  const olds = [...parent.childNodes];
  const keyed = new Map();
  for (const n of olds) { const k = keyOf(n); if (k !== null && !keyed.has(k)) keyed.set(k, n); }
  const plain = olds.filter((n) => keyOf(n) === null);
  let next = 0;
  const result = wanted.map((n) => {
    const k = keyOf(n);
    let old = null;
    if (k !== null) { old = keyed.get(k) || null; keyed.delete(k); }
    else if (next < plain.length) old = plain[next++];
    if (old && sameKind(old, n)) { patchNode(old, n); return old; }
    return n;
  });
  const keep = new Set(result);
  for (const n of olds) if (!keep.has(n)) n.remove();
  result.forEach((n, i) => { if (parent.childNodes[i] !== n) parent.insertBefore(n, parent.childNodes[i] || null); });
}

/** Make `parent`'s children look like `children` (nodes, text, null left out), changing only what differs. */
export function patch(parent, ...children) {
  const wanted = children.flat().filter((c) => c !== null && c !== undefined && c !== false)
    .map((c) => (c instanceof Node ? c : document.createTextNode(String(c))));
  patchList(parent, wanted);
}

/** Make the element `old` look like `now` (same tag), keeping `old` on the page. Returns the element that is shown. */
export function patchElement(old, now) {
  if (!sameKind(old, now)) { old.replaceWith(now); return now; }
  patchNode(old, now);
  return old;
}

export function icon(name) {
  const span = el("span", { "data-icon": name });
  span.innerHTML = ICONS[name]; // constant markup, never server data
  return span;
}

/** A link that opens in a new tab without giving the page access to this one. */
export const external = (href, ...children) => el("a", { href, target: "_blank", rel: "noopener noreferrer" }, ...children);

export function setPre(pre, lines, emptyText) {
  const text = lines.length ? lines.join("\n") : emptyText;
  // Same text: leave the node alone, so a selection in the log survives the 2 s poll.
  if (pre.textContent === text) return;
  const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30;
  pre.textContent = text;
  if (atBottom) pre.scrollTop = pre.scrollHeight;
}

export const badge = (text, kind = "") => el("span", { class: "badge " + kind }, text);
export const banner = (kind, ...children) => el("div", { class: "banner " + kind }, ...children);

/** Card header: optional number in a blue circle, bold title, extra nodes, grey hint on the right. */
export function cardHead({ num, title, hint, big, extra = [] }) {
  return el("div", { class: "card-head" },
    num ? el("span", { class: "num" }, num) : null,
    title !== undefined ? el("h2", { class: big ? "big" : "" }, title) : null,
    ...extra,
    hint ? el("span", { class: "hint" }, hint) : null);
}

export function card(head, ...body) {
  const parts = body.filter((x) => x !== null && x !== undefined && x !== false);
  return el("section", { class: "card" }, cardHead(head), parts.length ? el("div", { class: "card-body" }, ...parts) : null);
}

/** A row of chips with one chosen. Options are [id, label, small text]. */
export function chips(options, current, onpick) {
  return el("div", { class: "seg" }, ...options.map(([id, label, small]) =>
    el("a", { class: "chip" + (id === current ? " on" : ""), role: "button", onclick: () => onpick(id) },
      label, small ? el("small", {}, small) : null)));
}

/** A labelled form field: short bold label, the input, a small grey explanation below. */
export function field(label, input, explain) {
  return el("label", { class: "f" }, el("b", {}, label), input, explain ? el("i", {}, explain) : null);
}

/** Whether a text fits what is typed in a search field: every word is in it, in any order and case. */
export function textMatches(text, query) {
  const lower = text.toLowerCase();
  return query.toLowerCase().split(/\s+/).every((word) => lower.includes(word));
}

/** The search field in the head of a list. `onquery` gets the trimmed text at every change; Esc empties it.
 * What is typed stays while the page patches itself (patch() leaves a field's value alone). */
export function searchField(onquery, hint = "Search name or model") {
  return el("input", { type: "search", class: "search", placeholder: hint, "aria-label": hint,
    autocomplete: "off", spellcheck: "false", oninput: (e) => onquery(e.target.value.trim()),
    onkeydown: (e) => { if (e.key === "Escape" && e.target.value) { e.preventDefault(); e.target.value = ""; onquery(""); } } });
}

export function facts(rows) {
  return el("dl", { class: "facts" }, ...rows.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v instanceof Node ? v : String(v))]));
}

// Named bars across redraws. A page that redraws every poll makes new bars, and a new element starts at its final
// width, so the CSS transition never ran and the bars jumped (user, 2026-12-10). A bar with a key starts where the
// last one with that key stands on the screen right now (measured, also in the middle of its move) and glides to the
// new value over one poll interval (.meter.smooth).
const lastBar = new Map();   // key -> { fill, target }
const clampPct = (pct) => Math.max(0, Math.min(100, Number(pct) || 0));

function shownPct(fill) {
  if (!fill.isConnected || !fill.parentElement) return null;
  const whole = fill.parentElement.getBoundingClientRect().width;
  return whole > 0 ? clampPct((100 * fill.getBoundingClientRect().width) / whole) : null;
}

/** Forget a named bar: its next one starts at its own value (a new request's progress from 0). */
export const forgetMeter = (key) => { lastBar.delete(key); };

/** A bar, 0-100. `key` names the bar across redraws (e.g. "load:CPU"), so it moves instead of jumping. */
export function meter(pct, key) {
  const target = clampPct(pct);
  const before = key !== undefined ? lastBar.get(key) : undefined;
  const from = before ? (shownPct(before.fill) ?? before.target) : target;
  const fill = el("div", { style: `width:${from.toFixed(1)}%`, "data-to": target.toFixed(1), "data-bar": key });
  if (key !== undefined) {
    lastBar.set(key, { fill, target });
    // two frames: the bar must be in the page with its start width before the change, or nothing animates
    if (Math.abs(from - target) > 0.05) requestAnimationFrame(() => requestAnimationFrame(() => { fill.style.width = `${target.toFixed(1)}%`; }));
  }
  return el("div", { class: key !== undefined ? "meter smooth" : "meter" }, fill);
}

/** A tile with a title, badges on the right, a line of text and an optional bar (dashboard, Hardware page). With
 * `help`, a "?" after the title; a click on it opens a short explanation (user, 2026-12-14). */
export function tile(title, badges, text, bar, help) {
  if (help) installTips();
  return el("div", { class: "tile", "data-help": help || null, "data-help-key": help ? title : null },
    el("div", { class: "h" }, title,
      help ? el("button", { class: "help-mark", type: "button", "aria-label": `What is ${title}?`, title: "What is this?" }, "?") : null,
      el("span", { class: "grow" }), ...badges),
    el("p", {}, text), bar);
}

// The explanation box: one element in <body>, position fixed (style.css, .tile-help). A click on a tile's "?" opens
// it below the tile (above it near the window's bottom); its x, Esc, a click anywhere outside it or a second click on
// the "?" close it. It is not inside the tile because the dashboard draws its tiles anew every second (a box inside
// them would go with every redraw, and the card would cut it off at its edge); it finds its tile again by the title
// (data-help-key) to follow it when the page scrolls.
let tipBox = null;
let tipText = null;
let tipKey = null;

function tipTile(key) {
  return [...document.querySelectorAll(".tile[data-help-key]")].find((t) => t.dataset.helpKey === key) || null;
}

function placeTip() {
  if (tipKey === null) return;
  const t = tipTile(tipKey);
  if (!t) { closeTip(); return; }
  const r = t.getBoundingClientRect();
  // every box as wide as two tiles side by side (half the tile area, 12 px gap; user, 2026-12-14); a narrower window
  // makes it narrower and taller, below 640 px of tile area it takes the area's whole width
  const area = (t.closest(".tiles") || t).parentElement.getBoundingClientRect();
  const width = Math.min(Math.max(area.width >= 640 ? Math.round((area.width - 12) / 2) : Math.round(area.width), Math.round(r.width)),
    window.innerWidth - 16);   // never narrower than its own tile, never wider than the window
  tipBox.style.width = `${width}px`;
  // from the tile's left edge, moved left as far as needed to stay inside the tile area and the window
  const left = Math.min(r.left, area.right - width, window.innerWidth - width - 8);
  tipBox.style.left = `${Math.round(Math.max(8, left))}px`;
  const below = r.bottom + 6, above = r.top - 6 - tipBox.offsetHeight;
  tipBox.style.top = `${Math.round(below + tipBox.offsetHeight > window.innerHeight - 8 && above > 8 ? above : below)}px`;
}

function openTip(t) {
  tipKey = t.dataset.helpKey;
  tipText.textContent = t.dataset.help;
  tipBox.setAttribute("aria-label", `${tipKey}: explanation`);
  tipBox.classList.add("on");
  placeTip();
}

function closeTip() {
  tipKey = null;
  if (tipBox) tipBox.classList.remove("on");
}

function installTips() {
  if (tipBox) return;
  tipText = el("div", {});
  tipBox = el("div", { class: "tile-help", role: "dialog" }, tipText,
    el("button", { class: "icon close", type: "button", title: "Close", "aria-label": "Close", onclick: closeTip }, icon("close")));
  document.body.append(tipBox);
  // one listener for every tile, also the ones drawn later
  document.addEventListener("click", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (target && target.closest(".tile-help")) return;               // inside the box: it stays
    const mark = target && target.closest(".help-mark");
    const t = mark && mark.closest(".tile[data-help-key]");
    if (t && t.dataset.helpKey !== tipKey) openTip(t);
    else closeTip();                                                  // outside, or the open tile's "?" again
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && tipKey !== null) closeTip(); });
  window.addEventListener("scroll", placeTip, true);
  window.addEventListener("resize", placeTip);
  window.addEventListener("hashchange", closeTip);
}
