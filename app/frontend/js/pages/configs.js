// The Model configs page: every saved config, in the same groups as on the dashboard (js/config-groups.js).
import { state } from "../state.js";
import { el, icon, go, badge, banner, cardHead, meter, patch, patchElement } from "../dom.js";
import { titleOf, ramModeLabel, catalogRow } from "../catalog.js";
import { modelState, stateBadge, picturesBadge, progressOf, ownDownload, offeredBadge, loadButton, taggedLine, unloadActive } from "../model-state.js";
import { configGroups } from "../config-groups.js";
import { downloadButton } from "./downloads.js";
import { setCrumb, showView } from "../shell.js";

export function configsPage() {
  setCrumb({ text: "Model configs" });
  const rows = el("div", { class: "rows" });
  let head = el("div");
  const groups = configGroups(rows, update);
  showView(el("section", { class: "card" }, head, rows));

  function configRow(c, place, moveMenu) {
    const st = modelState(c.name);
    // one line here: the Supervisor's own count where it says more than Strata's (ownDownload())
    const prog = st === "loading" ? ownDownload() || progressOf(state.activeLaunch) : null;
    return el("div", { class: "row", onclick: () => go(`#/configs/${c.name}`), "data-key": `row:${place}:${c.name}` },
      el("div", { class: "grow" },
        // the config's name is the main thing, its model below it, as on the dashboard (user, 2026-12-30)
        el("div", { class: "title mono" }, c.name),
        el("div", { class: "sub" }, c.error ? el("span", { class: "error-text" }, c.error)
          : `${titleOf(c.config, c.name)} · ${c.config.context} · ${ramModeLabel(c.config)}`)),
      prog ? el("div", { class: "row-progress" },
        el("div", { class: "progress", title: taggedLine(prog.text) }, taggedLine(prog.text)),
        prog.pct !== null ? meter(prog.pct, "progress:strata") : null) : null,
      c.config && !c.config.model_path ? offeredBadge(catalogRow(c.config)) : null,
      picturesBadge(c.config),
      stateBadge(st),
      moveMenu,
      el("button", { class: "icon", title: "Open", onclick: (e) => { e.stopPropagation(); go(`#/configs/${c.name}`); } }, icon("open")),
      downloadButton(c.name, false),
      loadButton(c.name, false));
  }

  function update() {
    const status = state.status;
    const list = state.models ? state.models.configs : [];
    const built = groups.build(configRow);
    const ready = list.filter((c) => modelState(c.name) === "ready").length;
    head = patchElement(head, cardHead({ title: "Model configs", extra: [
      built.search, built.count,
      ready ? badge("1 ready", "ok") : badge("none loaded"),
      el("div", { class: "grow" }),
      el("button", { disabled: !(status && status.model.active) || (status && status.model.busy), onclick: unloadActive }, icon("stop"), "Unload"),
      el("button", { class: "primary", onclick: () => go("#/new") }, icon("plus"), "New config"),
      el("div", { class: "list-tools hint" }, ...built.tools)] }));
    const ignored = (state.models && state.models.invalid_files) || [];
    const ignoredNote = ignored.length ? el("div", { class: "row static" }, banner("warn grow",
      `Ignored in /config/models: ${ignored.join(", ")}. Model names use lowercase letters, digits, '-' and '_' and start `
      + "with a letter. Rename the file to use it.")) : null;
    patch(rows, built.error ? el("div", { class: "row static" }, banner("error grow", built.error)) : null, ...built.rows, ignoredNote);
  }
  update();
  groups.load();
  return { update };
}
