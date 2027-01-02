// The Settings page: the supervisor's own settings (GET/POST /api/settings, web/settings.py), one card per section and
// an index of them at the top. Every change is saved at once, without a Save button; a green line says so (save-notes.js).
// The "TOML View" switch above the index shows the files instead (toml-view.js).
import { api } from "../api.js";
import { el, card, field } from "../dom.js";
import { diskLabel } from "../disks.js";
import { loadViews } from "../page-views.js";
import { refresh } from "../state.js";
import { setCrumb, showView } from "../shell.js";
import { tomlView } from "../toml-view.js";

// The sections in their order: [id, title, builder]. The id is also the link, #/settings/<id>, and the section's file
// (web/settings.py, FILES); a new section gets its entry here and is in the index with it. A builder gets the settings,
// changes them in place and saves the section it changed by name; it returns { body, extra } (extra: nodes beside the
// section's title).
const SECTIONS = [
  ["dashboard", "Dashboard", dashboardSection],
  ["disks", "Disks", disksSection],
  ["downloads", "Downloads", downloadsSection],
];
// The files the TOML View shows. The config groups and the page views have no section: they are set on their pages.
const FILES = [["dashboard", "Dashboard"], ["model-config-groups", "Model config groups"], ["page-views", "Page views"], ["disks", "Disks"], ["downloads", "Downloads"]];

function jump(id) {
  const node = document.getElementById(`settings-${id}`);
  if (node) node.scrollIntoView({ behavior: "smooth", block: "start" });
}

const index = (entries) => el("nav", { class: "seg", "aria-label": "Sections" }, ...entries.map(([id, title]) =>
  el("a", { class: "chip", href: `#/settings/${id}`, onclick: (e) => {
    e.preventDefault();
    history.replaceState(null, "", `#/settings/${id}`);   // the address names the section; the page is not built anew for it
    jump(id);
  } }, title)));

export function settingsPage(section) {
  setCrumb({ text: "Settings" });
  const page = el("div", { class: "stack" });
  showView(page);
  let broken = false;   // a file cannot be read: its text is shown, to put it right
  const view = tomlView({ gui, settled: () => last, head: () => index(FILES), savedText: "Settings saved.",
    onsaved: () => { refresh(); loadViews(); },
    files: FILES.map(([id, title]) => ({ id: `settings-${id}`, title, url: `/api/settings/toml/${id}` })) });
  page.append(...view.nodes);
  view.ready.then(() => (broken ? view.openEditors() : null)).then(() => { if (section) jump(section); });

  async function gui(box) {
    const data = await api("/api/settings");
    broken = data.errors.length > 0;
    view.notes.error(data.errors.join("\n"));
    const saveNow = (...names) => save(box, Object.fromEntries(names.map((name) => [name, data.settings[name]])));
    box.replaceChildren(index(SECTIONS), ...SECTIONS.map(([id, title, build]) => {
      const { body, extra } = build(data.settings, saveNow, data);
      return el("div", { id: `settings-${id}`, class: "settings-section" }, card({ title, extra }, body));
    }));
  }

  // One save after the other, so that two quick changes reach the server in their order. After a refused one the page
  // shows again what is really saved.
  let last = Promise.resolve();
  function save(box, changes) {
    last = last.then(async () => {
      try {
        await api("/api/settings", changes);
        view.notes.saved("Settings saved.");
        refresh();
      } catch (e) {
        try { await gui(box); } catch (again) { /* not reachable: the top bar says it */ }
        view.notes.error(e.message);
      }
    });
  }

  return { unsaved: view.unsaved };
}

function switchLine(label, checked, onchange, disabled = false) {
  const input = el("input", { type: "checkbox", class: "switch", role: "switch", onchange: () => onchange(input.checked) });
  input.checked = checked;
  input.disabled = disabled;
  return { input, node: el("label", { class: "switch-line" }, input, el("b", {}, label)) };
}

// "Disks" under Dashboard and "Show on Dashboard" under Disks are one setting with two switches (user, 2027-01-02).
let diskSwitches = [];
function diskSwitch(label, settings, save) {
  const line = switchLine(label, settings.dashboard.view.disks, (on) => {
    settings.dashboard.view.disks = on;
    settingsChanged(settings);
    save("dashboard");
  });
  diskSwitches.push(line.input);
  return line.node;
}
let showAll = null;   // the slider beside the title "Dashboard": on while everything is on; switches all on or all off

/** Bring the controls that depend on others up to date. */
function settingsChanged({ dashboard, disks }) {
  const noDisk = !disks.monitor.ids.length;
  showAll.checked = Object.values(dashboard).every((table) => Object.entries(table).every(([name, on]) => on || (name === "disks" && noDisk)));
  for (const input of diskSwitches) {
    input.checked = dashboard.view.disks;
    input.disabled = noDisk;
  }
}

function dashboardSection(settings, save) {
  diskSwitches = [];   // the first section: the page is built anew
  const inputs = [];   // [table, name, input]
  const line = (table) => ([name, label]) => {
    const { input, node } = switchLine(label, settings.dashboard[table][name], (on) => {
      settings.dashboard[table][name] = on;
      settingsChanged(settings);
      save("dashboard");
    });
    inputs.push([table, name, input]);
    return node;
  };
  const all = switchLine("Show all", false, (on) => {
    for (const [table, name, input] of inputs) settings.dashboard[table][name] = input.checked = on;
    if (settings.disks.monitor.ids.length) settings.dashboard.view.disks = on;
    settingsChanged(settings);
    save("dashboard");
  });
  showAll = all.input;
  const body = el("div", { class: "col-12" },
    el("div", { class: "switch-grid" }, ...[["load", "Load"], ["memory", "Memory"]].map(line("view")), diskSwitch("Disks", settings, save)),
    el("p", { class: "hint flush" }, "Disks: first choose one in the section Disks."),
    el("b", {}, "Tiles of the loaded model"),
    el("div", { class: "switch-grid" }, ...[["phase", "Phase"], ["speed", "Speed"], ["queue", "Queue"], ["context", "Context"],
      ["drafter", "Drafter"], ["experts", "Experts"]].map(line("model-tiles"))));
  return { body, extra: [all.node] };
}

function disksSection(settings, save, data) {
  const chosen = settings.disks.monitor.ids[0] || "";
  const gone = chosen && !data.disks.some((d) => d.id === chosen);
  const select = el("select", { onchange: () => {
    settings.disks.monitor.ids = select.value ? [select.value] : [];
    settingsChanged(settings);
    save("disks");
  } },
    el("option", { value: "" }, "None"),
    gone ? el("option", { value: chosen }, `Not found: ${chosen}`) : null,
    ...data.disks.map((d) => el("option", { value: d.id }, diskLabel(d))));
  select.value = chosen;
  const body = el("div", { class: "col-12" },
    field("Disk", select, "Shows this disk's load and its read and write speed on the Hardware page. Choose the one your "
      + "models are on. The figures are the whole server's, not only Strata's."),
    diskSwitch("Show on Dashboard", settings, save));
  settingsChanged(settings);   // the last control that depends on others is there now
  return { body };
}

function downloadsSection({ downloads }, save, data) {
  const { queue, window: span } = downloads;
  const beside = switchLine("Download while a model is loaded", queue.beside_loaded_model, (on) => { queue.beside_loaded_model = on; save("downloads"); });
  const time = (label, name) => {
    // The browser reports every step while a time is typed (01:00 on the way to 17:00), and each could stop a running
    // download: saved a second after the last one, or when the field is left.
    let timer = null;
    const keep = () => {
      clearTimeout(timer);
      if (!input.value) input.value = span[name];   // emptied: the old time stays
      if (input.value === span[name]) return;
      span[name] = input.value;
      save("downloads");
    };
    const input = el("input", { type: "time", required: true, onblur: keep,
      onchange: () => { clearTimeout(timer); timer = setTimeout(keep, 1000); } });
    input.value = span[name];
    input.disabled = !span.enabled;
    return { input, node: field(label, input) };
  };
  const from = time("From", "from"), to = time("To", "to");
  const limited = switchLine("Download only at certain times", span.enabled, (on) => {
    span.enabled = on;
    from.input.disabled = to.input.disabled = !on;
    save("downloads");
  });
  return { body: el("div", { class: "col-12" },
    beside.node,
    el("p", { class: "hint flush" }, "A download can slow the loaded model down. Off: the queue waits until the model is unloaded."),
    limited.node,
    el("div", { class: "time-span" }, from.node, to.node),
    el("p", { class: "hint flush" }, "For the download queue, also over midnight; two equal times are the whole day. What is running at the end stops and goes on by itself the next time; "
      + "pieces that were not finished are downloaded again. A model you load is downloaded at any time."),
    el("p", { class: "hint flush" }, "The container's clock: ", el("span", { class: "stand-out" }, `${data.clock.time} (${data.clock.zone})`),
      ". If that is not your time, start the container with your time zone, e.g. -e TZ=Europe/Vienna.")) };
}
