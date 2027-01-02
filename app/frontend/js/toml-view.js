// The "TOML View" switch (user, 2027-01-02, after Unraid's basic/advanced view): off shows the page's normal controls,
// on the files behind them as text. Shared by the Settings page and a config's Settings tab.
import { api } from "./api.js";
import { el, banner, card, patch } from "./dom.js";
import { saveNotes } from "./save-notes.js";

export const DISCARD = "There are unsaved changes. Discard them?";

/**
 * files      the files, each with a field and a Save button of its own (user, 2027-01-02): { url, title, id }. GET url gives
 *            { text, file, error } (error: why the file cannot be used), POST takes { text }; the server checks the text
 *            and refuses a faulty one. id: the element's id, to jump to
 * gui(box)   fills the box with the normal controls; returns (or resolves to) a function that says whether something
 *            in them is not saved yet, or nothing when they save by themselves
 * settled()  optional: resolves when the normal controls have no save on its way any more
 * head()     optional: a node above the editors
 * hint       a text above the editors (null: none); savedText: the green line; onsaved(): after a good save
 * open       start with the editors: a file that cannot be read can only be put right there
 *
 * Returns { nodes, notes, openEditors(), ready, unsaved() }; the page passes unsaved() on to the router (main.js).
 */
export function tomlView({ files, gui, settled, head, hint, savedText, onsaved, open }) {
  const notes = saveNotes();
  const box = el("div", { class: "stack" });
  const toggle = el("input", { type: "checkbox", class: "switch", role: "switch", onchange: () => {
    if (dirty() && !confirm(DISCARD)) { toggle.checked = !toggle.checked; return; }
    show();
  } });
  const clean = () => false;
  let dirty = clean;

  async function show() {
    toggle.disabled = true;
    dirty = clean;
    notes.error(null);
    try {
      if (toggle.checked) {
        if (settled) await settled();
        const editors = (await Promise.all(files.map((f) => api(f.url)))).map((data, i) => editor(files[i], data));
        dirty = () => editors.some((e) => e.dirty());
        box.replaceChildren(...[head ? head() : null, hint ? el("div", { class: "banner note" }, hint) : null,
          el("p", { class: "hint flush" }, "You can write comments (#), but the normal view writes a file anew when it saves: your comments are gone then."),
        ].filter(Boolean), ...editors.map((e) => e.node));
      } else {
        box.replaceChildren();
        dirty = (await gui(box)) || clean;
      }
    } catch (e) { notes.error(e.message); }
    toggle.disabled = false;
  }

  function editor({ url, title, id }, { text, file, error }) {
    let saved = text;
    const area = el("textarea", { class: "mono toml", spellcheck: "false", autocomplete: "off", autocapitalize: "off", wrap: "off",
      rows: Math.max(6, text.split("\n").length + 2), "aria-label": file, oninput: () => mark() });
    area.value = text;
    // why this file cannot be used or was not saved, right above its Save button
    const fault = el("div", {});
    const say = (why) => { fault.classList.toggle("hidden", !why); patch(fault, why ? banner("error", why) : null); };
    const saveBtn = el("button", { class: "primary big", onclick: save }, "Save");
    const undoBtn = el("button", { class: "big", onclick: () => { area.value = saved; say(error); mark(); } }, "Discard changes");
    const isDirty = () => area.value !== saved;
    function mark() { saveBtn.disabled = undoBtn.disabled = !isDirty(); }
    async function save() {
      const sent = area.value;
      saveBtn.disabled = true;
      try {
        await api(url, { text: sent });
        saved = sent;
        error = null;
        say(null);
        notes.saved(savedText);
        if (onsaved) await onsaved();
      } catch (e) { say(e.message); }
      mark();   // what was typed while it was saving is not saved yet
    }
    say(error);
    mark();
    return { dirty: isDirty, node: el("div", { id, class: "settings-section" },
      card({ title, hint: el("span", { class: "mono" }, file) }, el("div", { class: "col-12" }, area, fault, el("div", { class: "seg inline" }, saveBtn, undoBtn)))) };
  }

  function openEditors() {
    toggle.checked = true;
    return show();
  }

  const nodes = [el("label", { class: "switch-line" }, toggle, el("b", {}, "TOML View")), notes.errorBox, box];
  const ready = open ? openEditors() : show();
  return { nodes, notes, openEditors, ready, unsaved: () => toggle.checked && dirty() };
}
