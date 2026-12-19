// Inputs the settings form builds its sections from.
import { el } from "../dom.js";
import { FAMILY_OPTIONS } from "../catalog.js";

export const input = (attrs) => el("input", { autocomplete: "off", ...attrs });

export const select = (fname, value, options) => el("select", { name: fname },
  ...options.map(([v, t]) => el("option", { value: v, selected: v === value }, t)));

/** Labelled field with a node of its own for the explanation, so the form can change the text. */
export const explained = (label, control, explain) => el("label", { class: "f" }, label instanceof Node ? label : el("b", {}, label), control, explain);

/**
 * The fields of every family's own options (FAMILY_OPTIONS), basic or advanced. All are built hidden; form.js shows
 * those of the chosen family. Each control goes into `controls` (engine kind -> option name -> input), where formConfig
 * reads it; two families can have an option of the same name (effort), each with its own field.
 */
export function familyFields(cfg, basic, controls) {
  return Object.entries(FAMILY_OPTIONS).flatMap(([kind, opts]) => opts.filter((o) => Boolean(o.basic) === basic).map((o) => {
    const control = o.number
      ? input({ name: o.name, class: "mono", type: "number", min: o.number[0], max: o.number[1], placeholder: o.unit, value: cfg[o.name] || "" })
      : select(o.name, cfg[o.name] || "", o.choices);
    (controls[kind] = controls[kind] || {})[o.name] = control;
    return el("label", { class: "f hidden", "data-family-kind": kind }, el("b", {}, o.label), control, el("i", {}, o.hint));
  }));
}
