// Settings form, section 3 "Cards": Strata's choice, or a role per card (main, helper, off), the text --gpu-roles takes.
import { state, backend } from "../state.js";
import { el, card, chips } from "../dom.js";
import { byBackend } from "../catalog.js";
import { parseRoles, defaultRoles } from "../estimate.js";

const AUTO_TEXT = "Strata's choice: Strata picks the cards and their roles when the model loads. Pick a role on a card to set them yourself.";
const TP_TEXT = "Tensor parallelism is on (under Advanced): both cards work on every layer together, one request at a time. It is made for two "
  + "equal cards; we could test it only with an RTX 3090 and an RTX 5060 Ti.";
const CARDS_HINT = "Strata's choice, or exactly one card main. The numbers are the ones --gpu-roles expects; engine logs (CUDA0, "
  + "CUDA1) and plan texts (GPU 1, GPU 2) count differently.";

export function cardsSection(ctx) {
  const gpus = () => (state.status ? state.status.gpus : []);
  let roles = parseRoles(ctx.cfg.gpu_roles);
  // No roles saved (gpu_roles ""): Strata picks the cards at load time (no --gpu-roles). Kept until a role is picked.
  let autoRoles = gpus().length > 0 && !ctx.cfg.gpu_roles;
  let syncedEngine = null;  // the engine of the last sync(), null before the first
  // Qwen4 takes a second card with a role only for tensor parallelism
  const oneCard = () => byBackend(ctx.engine.oneCard, backend()) && !ctx.tensorParallel();
  const engineNote = () => (ctx.tensorParallel() ? TP_TEXT : byBackend(ctx.engine.cardsNote, backend()));

  const quick = el("div");
  const gpuTiles = el("div", { class: "tiles" });
  const cardsNote = el("div", { class: "banner note hidden" });
  const cardLimitWarn = el("div", { class: "banner warn hidden" });  // more cards on than Strata uses for this model
  const tpWarn = el("div", { class: "banner warn hidden" }, "Strata Supervisor warning: Tensor parallelism is on and needs exactly two cards. "
    + "Switch on two cards here, or set Tensor parallelism under Advanced to Strata's choice.");
  const node = card({ num: 3, title: "Cards", hint: "which GPU does what" }, tpWarn, cardLimitWarn, cardsNote, quick, gpuTiles,
    el("div", { class: "hint" }, gpus().length ? CARDS_HINT : "No cards found. Strata chooses."));

  function rolesText() {
    if (autoRoles) return "";
    return gpus().map((g) => `${g.index}=${roles[g.index] || "off"}`).join(",");
  }

  function render() {
    const list = gpus();
    const current = rolesText();
    const options = [["auto", "Strata's choice"], ...list.map((g) => [`only-${g.index}`, `Only ${g.index}`, g.name])];
    if (list.length > 1 && !oneCard()) options.push(["split", "Split over all cards"]);
    const onlyText = (i) => list.map((x) => `${x.index}=${x.index === i ? "main" : "off"}`).join(",");
    const only = list.find((g) => current === onlyText(g.index));
    const chosenQuick = autoRoles ? "auto" : list.length > 1 && current === defaultRoles() ? "split" : only ? `only-${only.index}` : "";
    quick.replaceChildren(list.length ? chips(options, chosenQuick, (id) => {
      autoRoles = id === "auto";
      roles = autoRoles ? {} : parseRoles(id === "split" ? defaultRoles() : onlyText(Number(id.slice(5))));
      render();
    }) : el("span"));
    gpuTiles.classList.remove("invalid");
    gpuTiles.replaceChildren(...list.map(tile));
    cardsNote.textContent = autoRoles ? AUTO_TEXT : engineNote();
    cardsNote.classList.toggle("hidden", !autoRoles && (!engineNote() || list.length < 2));
    // Hy4-Flash and Inkling-2-Mini use only so many cards; Strata drops the last ones, and the main card is last.
    const inUse = autoRoles ? 0 : cardsOn();
    const limit = ctx.tensorParallel() ? Math.max(2, ctx.engine.cardLimit(backend())) : ctx.engine.cardLimit(backend());
    cardLimitWarn.textContent = `Strata uses at most ${limit} cards for this model on this backend. Set the others to Off, or the main card may be left out.`;
    cardLimitWarn.classList.toggle("hidden", inUse <= limit);
    tpWarn.classList.toggle("hidden", !ctx.tensorParallel() || (autoRoles ? list.length >= 2 : inUse === 2));
    ctx.run.updateRequestsWarn();
    ctx.memory.updateReserveLabels();
    ctx.memory.updateEstimates();
    // the number of cards can limit the parallel requests (run.js, splitOneRequest)
    if (ctx.checks) ctx.checks.check(ctx.run.fields.parallel);
  }

  function tile(g) {
    const role = autoRoles ? null : roles[g.index] || "off";  // null: Strata's choice, no role shown
    return el("div", { class: "tile" + (role && role !== "off" ? " on" : "") },
      el("div", { class: "h" }, el("span", { class: "idx" }, String(g.index)), el("span", {}, g.name)),
      el("div", { class: "hint" }, g.vram_total_mib ? `${(g.vram_total_mib / 1024).toFixed(0)} GiB VRAM` : "VRAM unknown"),
      el("div", { class: "roles" }, ...["main", "helper", "off"].map((r) => oneCard() && r === "helper"
        ? el("a", { class: "chip disabled", title: "This model runs on the main card only." }, r)
        : el("a", { class: "chip" + (r === role ? " on" : ""), role: "button", onclick: () => setRole(g.index, r) }, r))));
  }

  const cardsOn = () => gpus().filter((g) => (roles[g.index] || "off") !== "off").length;
  const helpersOff = () => { for (const k of Object.keys(roles)) if (roles[k] === "helper") roles[k] = "off"; };

  function setRole(index, role) {
    if (autoRoles) {  // from Strata's choice to own roles: start from the usual default, then apply the pick
      autoRoles = false;
      roles = parseRoles(defaultRoles());
      if (oneCard() || ctx.engine.startOneCard) helpersOff();
    }
    if (role === "main") for (const k of Object.keys(roles)) if (roles[k] === "main") roles[k] = oneCard() ? "off" : "helper";
    roles[index] = role;
    render();
  }

  return {
    node, gpuTiles, render, rolesText,
    /** How many cards the model may run on: every card with Strata's choice. */
    inUse: () => (autoRoles ? gpus().length : cardsOn()),
    /**
     * A one-card engine turns the helpers off (form.js, sync). Those that start on one card (startOneCard) only when chosen
     * anew, so a saved second card stays.
     */
    sync() {
      const chosenNow = ctx.engine.id !== syncedEngine && !(syncedEngine === null && ctx.entry);
      if (oneCard() || (ctx.engine.startOneCard && chosenNow)) helpersOff();
      syncedEngine = ctx.engine.id;
      render();
    },
    values: () => ({ gpu_roles: gpus().length ? rolesText() : "" }),
  };
}
