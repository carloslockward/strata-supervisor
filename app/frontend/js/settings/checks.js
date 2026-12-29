// Checks while typing: a field turns red as soon as its value is wrong, and back when it is right. The rules mirror
// model_config.py, so most mistakes show before Save. Hovering a red field tells why.
import { textNode } from "../dom.js";
import { FAMILY_OPTIONS } from "../catalog.js";

const whole = (v, lo, hi) => /^\d+$/.test(v) && Number(v) >= lo && Number(v) <= hi;

/** The rules of every section, in the order Save reports them; then the family options with numbers. */
export function formChecks(ctx, err) {
  const { model, run, memory, advanced, cards } = ctx;
  const rules = new Map([
    ...model.rules(), ...run.rules(), ...memory.rules(), ...advanced.rules(),
    ...Object.entries(FAMILY_OPTIONS).flatMap(([kind, opts]) => opts.filter((o) => o.number).map((o) => [ctx.familyControls[kind][o.name],
      (v) => v === "" || whole(v, o.number[0], o.number[1]) ? "" : `Empty, 0 or a whole number up to ${o.number[1]} ${o.unit}.`])),
  ]);

  /** Check one field; marks it red with the reason as tooltip, or clears the mark. Returns the reason or "". */
  function check(node, saving = false) {
    const rule = rules.get(node);
    const why = rule ? rule(node.value.trim(), saving) : "";
    markField(node, why);
    return why;
  }

  function markField(node, why) {
    node.classList.toggle("invalid", Boolean(why));
    if (why) node.title = why; else node.removeAttribute("title");
  }

  /** The field a message from the server is about, so it can be marked as well. */
  function fieldOfMessage(text) {
    const t = text.toLowerCase();
    const m = model.fields, r = run.fields, mem = memory.fields, a = advanced.fields;
    const map = [[/context size/, r.context], [/is not a version|set a version/, m.modelInput], [/model family/, m.familyInput],
      [/model folder/, m.pathInput], [/^parallel/, r.parallel], [/ram budget/, mem.budget], [/^vram_reserve_later_mib/, mem.reserveLater],
      [/^vram_reserve_mib/, mem.reserve], [/key=value|advanced|set by the form|extra_set/, a.extraSet], [/^notes/, a.notes],
      [/card role|one card the role main|two roles/, cards.gpuTiles], [/^kv /, r.kv], [/^vision /, r.vision], [/^mtp /, r.mtp],
      [/^drafting |no drafter to choose/, r.drafting]];
    const hit = map.find(([re]) => re.test(t));
    if (hit) return hit[1];
    const opt = (FAMILY_OPTIONS[ctx.engine.id] || []).find((o) => t.startsWith(o.name + " "));
    return opt ? ctx.familyControls[ctx.engine.id][opt.name] : null;
  }

  /** An error of Save or Plan: the text beside the buttons, and its field marked, opened and in view. */
  function showError(e) {
    err.replaceChildren(textNode(e.message));
    const node = e.field || fieldOfMessage(e.message);
    if (!node) return;
    markField(node, e.message);
    if (node.closest("details")) node.closest("details").open = true;
    node.scrollIntoView({ behavior: "smooth", block: "center" });
    if (node.focus) node.focus({ preventScroll: true });
  }

  /** All checks before Save or Plan. The first wrong field is reported with the field, so it can be marked. */
  function checkAll(c) {
    for (const node of rules.keys()) {
      if (node === memory.budgetInput && c.ram_mode !== "budget") { markField(node, ""); continue; }
      const why = check(node, true);
      if (why) throw Object.assign(new Error(why), { field: node });
    }
    cards.gpuTiles.classList.remove("invalid");
  }

  function wire() {
    for (const node of rules.keys()) node.addEventListener("input", () => check(node));
    for (const node of [model.fields.pathInput, model.fields.modelInput]) node.addEventListener("change", () => check(node));
  }

  return { check, showError, checkAll, wire };
}
