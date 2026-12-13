// The versions at the bottom of the sidebar and the changelog dialog.
import { api } from "./api.js";
import { $, el, badge, external } from "./dom.js";

const STRATA_REPO = "https://github.com/Niko1221/Strata";
const SUPERVISOR_REPO = "https://github.com/sognix/strata-supervisor";

// Bottom of the sidebar: the Strata base and this web UI (web/api.py, versions()). Fixed per image, so set once.
export function renderVersions(v) {
  const box = $("versions");
  if (!v || box.childElementCount) return;
  // Strata links to its repository, its version to that release's notes; "Supervisor" links to this project's
  // repository (user, 2026-12-13), its version opens our changelog.
  const strataVersion = /^[0-9]+(\.[0-9]+)*$/.test(v.strata)
    ? external(`${STRATA_REPO}/releases/tag/v${v.strata}`, v.strata) : v.strata;
  box.replaceChildren(
    el("span", {}, external(STRATA_REPO, "Strata"), " version"),
    el("span", { class: "mono", title: v.flavor ? `Strata image flavor: ${v.flavor}` : null }, strataVersion),
    el("span", {}, external(SUPERVISOR_REPO, "Supervisor"), " version"),
    el("span", { class: "mono" }, el("a", { href: "#", title: "Show the changelog",
      onclick: (e) => { e.preventDefault(); showChangelog(false); } }, v.supervisor)));
  showChangelog(true);
}

/** Inline Markdown of CHANGELOG.md: `code` and [text](https://…) links. Everything becomes DOM nodes, never raw HTML. */
function mdInline(text) {
  const out = [];
  const re = /`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(m[1] !== undefined ? el("code", {}, m[1]) : external(m[3], m[2]));
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** A changelog section: paragraphs and "- " bullets; indented lines continue the bullet or paragraph before them. */
function mdBlock(body) {
  const blocks = [];
  for (const raw of body.split("\n")) {
    const line = raw.trim();
    const last = blocks[blocks.length - 1];
    if (!line) { if (last) last.closed = true; continue; }
    const bullet = /^[-*] /.test(line);
    if (bullet) blocks.push({ bullet: true, text: line.slice(2) });
    else if (last && !last.closed && (last.bullet ? /^\s/.test(raw) : true)) last.text += " " + line;
    else blocks.push({ bullet: false, text: line });
  }
  const nodes = [];
  for (const b of blocks) {
    if (!b.bullet) { nodes.push(el("p", {}, mdInline(b.text))); continue; }
    if (!(nodes[nodes.length - 1] instanceof HTMLUListElement)) nodes.push(el("ul"));
    nodes[nodes.length - 1].append(el("li", {}, mdInline(b.text)));
  }
  return nodes;
}

let changelogOpen = false;
let popupChecked = false;

/**
 * The changelog in a dialog. `popup`: once after an update (web/changelog.py decides which sections are new); closing
 * it tells the server, which remembers the version in /config. Otherwise every section, the current one first.
 */
async function showChangelog(popup) {
  if (changelogOpen || (popup && popupChecked)) return;
  if (popup) popupChecked = true;
  let data;
  try { data = await api("/api/changelog"); } catch (e) { if (!popup) alert(e.message); return; }
  const fresh = new Set(data.unseen);
  const entries = popup ? data.entries.filter((x) => fresh.has(x.version)) : data.entries;
  if (popup && !entries.length) return;
  const section = (x) => el("section", { class: "cl-entry" + (x.version === data.current ? " current" : "") },
    el("h3", {}, `v${x.version}`, x.date ? el("span", { class: "muted" }, ` · ${x.date}`) : null,
      x.version === data.current ? badge("installed", "acc") : null),
    mdBlock(x.body));
  const dialog = el("dialog", { class: "changelog" });
  const close = () => dialog.close();
  const full = el("button", { type: "button", onclick: () => { close(); showChangelog(false); } }, "Full changelog");
  dialog.append(
    el("div", { class: "cl-head" },
      el("h2", {}, popup ? `What's new in Strata Supervisor ${data.current}` : "Changelog"),
      el("button", { type: "button", class: "icon", title: "Close", onclick: close }, "✕")),
    el("div", { class: "cl-body" }, entries.length ? entries.map(section) : el("p", { class: "muted" }, "The changelog is not available.")),
    el("div", { class: "cl-foot" }, popup ? full : null,
      el("button", { type: "button", class: "primary", onclick: close }, popup ? "Got it" : "Close")));
  dialog.addEventListener("close", () => {
    changelogOpen = false;
    dialog.remove();
    if (popup) api("/api/changelog/seen", {}).catch((e) => console.error(e));
  });
  dialog.addEventListener("click", (e) => { if (e.target === dialog) close(); });  // a click beside the box
  document.body.append(dialog);
  changelogOpen = true;
  dialog.showModal();
}
