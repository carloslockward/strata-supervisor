// Strata's answer to "what would loading this need" (strata launch --plan), on the overview and in the settings form.
import { el, banner, facts } from "./dom.js";

/** Strata's answer to `--plan --output json`: {"schema_version", "ok", "plan": {...}}, a refusal is {"ok": false, "error": {...}}. */
export function renderPlan(box, r) {
  box.replaceChildren();
  if (r.info) { box.append(banner("note", r.info)); return; }  // Hy4.1-Flash before its download: Strata cannot plan it yet
  if (!r.plan) { box.append(banner("error", r.text || `Strata error: strata launch --plan ended with exit code ${r.exit_code}.`)); return; }
  if (r.plan.ok === false && r.plan.error) { box.append(banner("error", r.plan.error.message || JSON.stringify(r.plan.error))); return; }
  const p = r.plan.plan || {};
  const warnings = p.warnings || [];
  warnings.forEach((w) => box.append(banner("warn", w)));
  if (!warnings.length) box.append(banner("note", "No warnings."));
  const rows = [];
  if (p.model && p.model.title) rows.push(["Model", p.model.title]);
  if (p.download) rows.push(["Download", p.download.text || (p.download.gb != null ? p.download.gb + " GB" : "unknown")]);
  if (p.drafting) rows.push(["Draft layer", String(p.drafting)]);
  if (p.speed) rows.push(["Speed", String(p.speed)]);
  if (p.flags) rows.push(["Strata settings", el("span", { class: "mono" }, String(p.flags))]);
  box.append(facts(rows));
}
