// A config's Chat tab: a small test chat with the loaded model.
//
// The conversation of each config while the page stays open (switching tabs keeps it; a reload clears it). Nothing is
// stored on the server. Requests go to /v1/chat/completions on this port (web/proxy.py) with the API key, streamed.
// Strata sends the thinking part as delta.reasoning_content and the answer as delta.content; the last chunk carries
// usage and timings (checked with Inkling-2-Mini, Strata 0.2.24).
import { api, chatKey } from "../api.js";
import { el, icon, banner, card, patch, textNode } from "../dom.js";
import { seesPictures } from "../catalog.js";
import { modelState } from "../model-state.js";
import { contextTokens, runningCount } from "../units.js";
import { renderMarkdown } from "../markdown.js";
import { explainChatError } from "../chat-errors.js";

const chats = new Map();  // config name -> { list: [{ role, content, reasoning, stats, error }], queue: [user messages], used: tokens,
                          //   controller: of the running answer, draw: renderLog() of the tab on the page }

/** A picture at window size over the page; Esc, a click beside it or the close button close it (user, 2026-12-10). */
export function showPicture(url, name) {
  const close = () => { overlay.remove(); document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  const overlay = el("div", { class: "picture-overlay", onclick: (e) => { if (e.target === overlay) close(); } },
    el("img", { src: url, alt: name || "picture", title: name || "" }),
    el("button", { class: "icon close", title: "Close (Esc)", onclick: close }, icon("close")));
  document.addEventListener("keydown", onKey);
  document.body.append(overlay);
}

// One element per picture, also back on the tab: a new one has no height until it is loaded.
const picture = (p) => p.node || (p.node = el("img", { src: p.url, alt: p.name, title: `${p.name} (click to enlarge)`, class: "zoom",
  onclick: () => showPicture(p.url, p.name) }));

/** A sent or queued message of the user; a queued one has its remove button. */
function userBubble(m, onRemove) {
  return el("div", { class: onRemove ? "msg user queued" : "msg user" },
    onRemove ? el("div", { class: "queued-head" }, el("span", { class: "small muted" }, "queued"),
      el("button", { class: "icon", title: "Remove from the queue", onclick: onRemove }, icon("trash"))) : null,
    ...(m.images || []).map(picture),
    m.content ? el("div", {}, m.content) : null);
}

// The answer's Markdown as HTML, rendered again only when its text changed (the log is redrawn for every chunk).
function answerBody(m) {
  if (m.showSource) return el("div", { class: "source" }, m.content);
  if (m.htmlFor !== m.content) { m.html = renderMarkdown(m.content); m.htmlFor = m.content; }
  const div = el("div", { class: "md" });
  div.innerHTML = m.html;  // markdown-it's output: raw HTML escaped, unsafe links dropped (js/markdown.js)
  return div;
}

/**
 * The line in an answer's place until its first word: how long the request runs. No word on where the picture is read:
 * Strata does not say it for every family. The first seconds show only the dots.
 */
export function waitText(startedMs, nowMs, withPicture) {
  const s = Math.floor((nowMs - startedMs) / 1000);
  if (!(s >= 3)) return "…";
  return `Strata Supervisor info: Waiting for the answer, ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}.`
    + (withPicture ? " Reading a picture can take minutes when the CPU does it." : "");
}

/** How full the context is, for the ring beside "New chat": green up to 50 %, yellow up to 75 %, then red (user, 2026-12-30). */
export function contextFill(used, max) {
  const pct = max > 0 ? Math.min(100, (100 * used) / max) : 0;
  const num = (n) => n.toLocaleString("en");
  return { pct, level: pct <= 50 ? "ok" : pct <= 75 ? "warn" : "bad",
    text: `${num(used)} tokens used / ${num(max)} tokens context (${pct > 0 && pct < 1 ? "under 1" : Math.round(pct)} %)` };
}

function botBubble(m, redraw) {
  const parts = [];
  if (m.reasoning) {
    const d = el("details", { class: "think" }, el("summary", { onclick: () => { m.thinkOpen = !d.open; } },
      m.content || m.error ? "Thinking" : "Thinking…"), el("div", {}, m.reasoning));
    // open while it thinks, closed once the answer starts, unless the user clicked it (the toggle event also fires
    // when the code sets open, so only a click counts)
    d.open = m.thinkOpen !== undefined ? m.thinkOpen : !m.content && !m.error;
    parts.push(d);
  }
  if (m.content) parts.push(answerBody(m));
  if (!m.content && !m.reasoning && !m.error) parts.push(el("div", { class: "muted waiting" }, waitText(m.started, Date.now(), m.withPicture)));
  if (m.error) parts.push(banner("error", m.error));
  if (m.error && explainChatError(m.error)) parts.push(banner("note", explainChatError(m.error)));
  const toggle = m.content ? el("button", { class: "link small", title: m.showSource ? "Show the answer formatted" : "Show the answer as the model wrote it (to copy it as is)",
    onclick: () => { m.showSource = !m.showSource; redraw(); } }, m.showSource ? "Formatted" : "Source") : null;
  if (m.stats || toggle) parts.push(el("div", { class: "line small muted" }, m.stats || "", el("div", { class: "grow" }), toggle));
  return el("div", { class: "msg bot" }, ...parts);
}

export function chatTab(body, name, entry) {
  if (!chats.has(name)) chats.set(name, { list: [], queue: [], used: 0 });
  const chat = chats.get(name);
  const list = chat.list;
  // Pictures: only for a config with the picture reader on whose build reads pictures (catalog `images`). They go to
  // Strata as data: URLs inside the request (OpenAI image_url parts; serve/frontend.py reads them; JPEG/PNG/BMP/GIF as
  // they are, other formats converted by Strata) and are kept nowhere but in this page's memory.
  const canSee = seesPictures(entry && entry.config);
  let pending = [];  // pictures for the next message: { name, url }
  const thumbs = el("div", { class: "thumbs" });
  const picker = el("input", { type: "file", accept: "image/*", multiple: true, class: "hidden" });
  const attach = el("button", { class: canSee ? "" : "hidden", title: "Add pictures (or paste or drop them here)",
    onclick: () => picker.click() }, icon("image"), "Picture");
  const pictureNote = el("div");
  // The list follows the answer while it stands at its end; a user reading further up stays there. Kept from the last
  // scroll, not measured at each redraw: back on this tab the list was drawn before it had its height, stood at the
  // top and never followed again (user, 2026-12-30).
  let follow = true, lastTop = 0;
  // Any move up lets go (a picture that grows below moves nothing), coming near the end again takes hold.
  const look = () => {
    const top = log.scrollTop, left = log.scrollHeight - top - log.clientHeight;
    if (left < 2) follow = true;
    else if (top < lastTop - 1) follow = false;
    else if (left < 40 && top > lastTop) follow = true;
    lastTop = top;
  };
  const log = el("div", { class: "chat", onscroll: look });
  const toEnd = () => { if (follow) { log.scrollTop = log.scrollHeight; lastTop = log.scrollTop; } };
  log.addEventListener("load", toEnd, true);   // a picture got its height
  const note = el("div");
  const input = el("textarea", { rows: 3, placeholder: "Message (Enter sends, Shift+Enter for a new line; while an answer runs it waits in the queue)" });
  const send = el("button", { class: "primary", onclick: () => submit() }, icon("play"), "Send");
  const stop = el("button", { class: "danger hidden", title: "Stop this answer; queued messages wait until you press Send",
    onclick: () => { chat.paused = true; if (chat.controller) chat.controller.abort(); } }, icon("stop"), "Stop");
  const clear = el("button", { onclick: () => { chat.queue.length = 0; chat.paused = false; if (chat.controller) chat.controller.abort();
    list.length = 0; chat.used = 0; drawn.clear(); follow = true; pending = []; renderThumbs(); renderLog(); } }, icon("trash"), "New chat");
  // How full the context is: what the last request filled, prompt and answer (Strata's `usage`); while an answer runs
  // the engine's own count (GET /api/live). The size is the loaded engine's, until it is read the config's.
  const ring = el("span", { class: "ctx-ring", role: "img" });
  let contextMax = null;
  function renderRing() {
    const { pct, level, text } = contextFill(chat.used, contextMax || contextTokens(entry && entry.config && entry.config.context));
    ring.className = `ctx-ring ${level}`;
    ring.style.setProperty("--pct", pct > 0 ? Math.max(3, pct) : 0);   // a little is still seen
    ring.title = text;
    ring.setAttribute("aria-label", text);
  }
  async function poll() {
    if (!ready()) { contextMax = null; return; }
    const during = chat.controller;
    if (contextMax && !during) return;
    let m = null;
    try { const live = await api("/api/live"); m = live.name === name ? live.metrics : null; } catch (e) { return; }
    if (!m) return;
    contextMax = m.engine.max_context || contextMax;
    // the count is of the request the engine reports: with a second one (another program) it may not be this chat's
    if (during && during === chat.controller && runningCount(m.live) === 1 && m.context_used) chat.used = m.context_used;
    renderRing();
  }
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } });

  function addFiles(files) {
    const images = [...files].filter((f) => f.type.startsWith("image/"));
    if (!images.length) return false;
    if (!canSee) {
      pictureNote.replaceChildren(banner("note",
        "Strata Supervisor info: This config reads no pictures. Turn on “Pictures (vision)” in its Settings and load it again."));
      return true;
    }
    for (const file of images) {
      const reader = new FileReader();
      reader.onload = () => { pending.push({ name: file.name || "pasted picture", url: reader.result }); renderThumbs(); };
      reader.readAsDataURL(file);
    }
    return true;
  }
  picker.addEventListener("change", () => { addFiles(picker.files); picker.value = ""; });
  input.addEventListener("paste", (e) => { if (e.clipboardData && addFiles(e.clipboardData.files)) e.preventDefault(); });

  function renderThumbs() {
    thumbs.replaceChildren(...pending.map((p, i) => el("div", { class: "thumb", title: p.name },
      picture(p),
      el("button", { class: "icon", title: "Remove", onclick: () => { pending.splice(i, 1); renderThumbs(); } }, icon("trash")))));
    fit();
  }
  const chatCard = card({ title: "Chat", hint: canSee ? "A quick test with the loaded model. Pictures go along with a message (button, paste or drop). Not saved."
    : "A quick test with the loaded model. Not saved." }, note, log, pictureNote, thumbs, input,
  el("div", { class: "line" }, send, stop, attach, picker, el("div", { class: "grow" }), ring, clear));
  body.append(chatCard);

  // Pictures dropped on the card (user, 2026-12-10): the same way as the button and paste. The hint shows while files
  // are dragged over it; the counter keeps it on while the pointer crosses the card's children.
  let dragDepth = 0;
  const hasFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
  chatCard.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth += 1; chatCard.classList.add("drop"); });
  chatCard.addEventListener("dragover", (e) => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } });
  chatCard.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) chatCard.classList.remove("drop"); });
  chatCard.addEventListener("drop", (e) => {
    dragDepth = 0;
    chatCard.classList.remove("drop");
    if (!hasFiles(e)) return;
    e.preventDefault();
    addFiles(e.dataTransfer.files);
  });
  if (canSee) chatCard.dataset.dropText = "Drop pictures here";
  else chatCard.dataset.dropText = "This config reads no pictures";

  // The message list takes the window's height below its top, minus the input and buttons and a margin, so the
  // card ends 40 px (the page's bottom padding) above the window's bottom edge and follows a resize (user, 2026-12-04).
  function fit() {
    if (!log.isConnected) { window.removeEventListener("resize", fit); return; }
    const top = log.getBoundingClientRect().top + window.scrollY;
    const below = chatCard.getBoundingClientRect().bottom - log.getBoundingClientRect().bottom;
    const height = `${Math.max(200, Math.floor(window.innerHeight - top - below - 40))}px`;
    if (log.style.height !== height) { log.style.height = height; toEnd(); }
  }
  window.addEventListener("resize", fit);

  const ready = () => modelState(name) === "ready";
  function update() {
    const ok = ready();
    patch(note, ...(ok ? [] : [banner("note", "Strata Supervisor info: The chat works only while this config is loaded. Load it first.")]));
    input.disabled = !ok;
    send.disabled = !ok;
    stop.classList.toggle("hidden", !chat.controller);
    send.title = chat.controller ? "Queue this message: it is sent when the answer has finished"
      : chat.queue.length ? "Send the queued messages, one after the other" : "";
    renderRing();
    fit();
  }

  // The bubbles on the page, each with the state it was drawn for. Only one that changed is drawn again, during an answer
  // that one alone (once per chunk): all of them anew gave every picture a new element without a height until it was
  // loaded, so the list shrank and the view jumped up to the first picture (user, 2026-12-30).
  const drawn = new Map();   // message -> { state, node }
  function kept(m, state, draw) {
    const old = drawn.get(m);
    if (old && state !== null && old.state === state) return old.node;
    const node = draw();
    drawn.set(m, { state, node });
    return node;
  }

  function renderLog() {
    look();   // chunks can come faster than the browser reports a scroll
    const bubbles = [...list.map((m) => kept(m, m.role === "user" || m.done ? `${Boolean(m.showSource)}` : null,
      () => (m.role === "user" ? userBubble(m) : botBubble(m, renderLog)))),
    ...chat.queue.map((m) => kept(m, "queued", () => userBubble(m, () => { chat.queue.splice(chat.queue.indexOf(m), 1); renderLog(); })))];
    if (!bubbles.length) bubbles.push(el("div", { class: "empty" }, "No messages yet."));
    const keep = new Set(bubbles);
    for (const n of [...log.childNodes]) if (!keep.has(n)) n.remove();
    bubbles.forEach((n, k) => { if (log.childNodes[k] !== n) log.insertBefore(n, log.childNodes[k] || null); });
    update();
    toEnd();
  }

  // Send: while an answer runs, the message goes to the queue (user, 2026-12-14); each queued message is sent when the
  // answer before it has finished, with the whole conversation so far. Stop and an error halt the queue until Send.
  function submit() {
    const text = input.value.trim();
    if (!ready()) return;
    if (text || pending.length) {
      chat.queue.push({ role: "user", content: text, images: pending });
      input.value = "";
      pending = [];
      pictureNote.replaceChildren();
      renderThumbs();
      follow = true;   // the own message and its answer are what the user wants to see now
    }
    if (!chat.controller && chat.queue.length) { chat.paused = false; next(); }
    else renderLog();
  }

  async function next() {
    if (chat.controller || chat.paused || !chat.queue.length || !ready()) { chat.draw(); return; }
    list.push(chat.queue.shift());
    const answer = { role: "assistant", content: "", reasoning: "", stats: "", error: "", started: Date.now(),
      withPicture: list.some((m) => m.images && m.images.length) };   // the whole conversation goes along
    list.push(answer);
    chat.controller = new AbortController();
    chat.draw();   // the tab may be left and opened again meanwhile: always the one that is on the page
    // only the waiting line's text changes each second; looked up each time, the tab may have been drawn anew
    const clock = setInterval(() => {
      const line = document.querySelector(".chat .waiting");
      if (line) line.replaceChildren(textNode(waitText(answer.started, Date.now(), answer.withPicture)));
    }, 1000);
    try {
      const messages = list.filter((m) => m !== answer && !m.error).map(toRequest);
      await streamAnswer(name, messages, chat.controller.signal, answer, () => chat.draw());
    } catch (e) {
      answer.error = e.name === "AbortError" ? "Strata Supervisor info: Stopped." : e.message;
      if (e.name !== "AbortError") chat.paused = true;
    }
    clearInterval(clock);
    if (answer.tokens && list.includes(answer)) chat.used = answer.tokens;
    chat.controller = null;
    answer.done = true;
    if (!list.includes(answer)) chat.paused = false;   // "New chat" during the answer
    next();
  }

  chat.draw = renderLog;
  renderLog();
  poll();
  return { update, poll };
}

/** A message as the OpenAI API takes it: plain text, or text and image_url parts. */
const toRequest = (m) => ({ role: m.role,
  content: m.images && m.images.length ? [...(m.content ? [{ type: "text", text: m.content }] : []),
    ...m.images.map((p) => ({ type: "image_url", image_url: { url: p.url } }))] : m.content });

function statsOf(chunk) {
  const t = chunk.timings || {}, u = chunk.usage || {};
  const out = [];
  if (typeof u.prompt_tokens === "number") out.push(`${u.prompt_tokens} tokens in`);
  if (typeof u.completion_tokens === "number") out.push(`${u.completion_tokens} out`);
  if (typeof t.predicted_per_second === "number") out.push(`${t.predicted_per_second.toFixed(1)} tok/s`);
  if (typeof t.prompt_per_second === "number") out.push(`prompt ${t.prompt_per_second.toFixed(1)} tok/s`);
  return out.join(" · ");
}

/** Sends the conversation and fills `answer` from the streamed chunks; calls onChunk after each read. */
async function streamAnswer(name, messages, signal, answer, onChunk) {
  const key = await chatKey();
  const response = await fetch("/v1/chat/completions", { method: "POST", signal,
    headers: { "Content-Type": "application/json", ...(key ? { Authorization: `Bearer ${key}` } : {}) },
    body: JSON.stringify({ model: name, stream: true, messages }) });
  if (!response.ok) {
    let msg = "";
    try { const d = await response.json(); msg = (d.error && (d.error.message || d.error)) || ""; } catch (e) { /* no JSON */ }
    // The placeholder's and the proxy's texts come tagged; anything else is Strata's answer.
    throw new Error(/^Strata/.test(msg) ? msg : `Strata error: ${msg || `HTTP ${response.status}`}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, cut).trim();
      buffer = buffer.slice(cut + 1);
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (data === "[DONE]") continue;
      let chunk;
      try { chunk = JSON.parse(data); } catch (e) { continue; }
      if (chunk.error) throw new Error(`Strata error: ${chunk.error.message || JSON.stringify(chunk.error)}`);
      const delta = (chunk.choices && chunk.choices[0] && chunk.choices[0].delta) || {};
      if (delta.reasoning_content) answer.reasoning += delta.reasoning_content;
      if (delta.content) answer.content += delta.content;
      if (chunk.usage || chunk.timings) answer.stats = statsOf(chunk);
      if (chunk.usage) answer.tokens = (chunk.usage.prompt_tokens || 0) + (chunk.usage.completion_tokens || 0);
    }
    onChunk();
  }
}
