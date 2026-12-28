// Strata's note on the drafter (/metrics engine.drafting_note), for the dashboard's Drafter tile.
//
// Inkling's probe writes one fixed sentence (Strata 0.2.30 terminal/strata_control/inkling_probe.py note()):
//   "Drafting on|off: a 128-token probe on this card measured 1.25x with drafting (code 1.60x, chat 0.97x)
//    (plain decoding 92 tok/s); it needs 1.10x."
// optionally followed by " This was measured for another placement and will be measured again.".
// Other families write other sentences (or none); those are shown unchanged (user, 2026-12-13: both).

const PROBE = /^Drafting (on|off): a (\d+)-token probe on this card measured ([\d.]+)x with drafting \(([^)]*)\)(?: \(plain decoding (\d+) tok\/s\))?; it needs ([\d.]+)x\.$/;

/** The figures of Inkling's probe sentence, or null for any other text (show that one as it is). */
export function parseDraftingNote(note) {
  if (typeof note !== "string") return null;
  const m = PROBE.exec(note.trim());
  if (!m) return null;
  return { on: m[1] === "on", tokens: Number(m[2]), gain: m[3], parts: m[4], plainTps: m[5] ? Number(m[5]) : null, need: m[6] };
}

/** The tile's line for a parsed probe, e.g. "1.25x with drafting (code 1.60x, chat 0.97x), needs 1.10x". */
export function probeLine(p) {
  return `${p.gain}x with drafting${p.parts ? ` (${p.parts})` : ""}, needs ${p.need}x`;
}

/**
 * Strata's word for the drafter (/metrics engine.drafting) as the tile may use it: null without one.
 * DeepSeek-V4.1-Flash-1214 always says "off", also while its drafter runs: Strata looks for `--draft`, its engine gets
 * `--dspark-gguf` (drafting.py engine_info(), 0.2.40, the same in 0.2.42). So there it counts only when the config turns
 * the drafter off and nothing was drafted. "" = a drafter without a word.
 * NemoChonk-Nano-95B-A7B: the same with `--dmtp5` (seen in 0.2.42), and Strata counts no drafted tokens for it, so null
 * (no values) when the engine itself says that it drafts (drafter_on, metrics.py). Else "off" is right.
 * Hy4.1-Flash: the same (seen in 0.2.44), as long as the config does not turn drafting off.
 */
export function draftingWord(engine, mtp, drafted) {
  const word = typeof engine.drafting === "string" && engine.drafting ? engine.drafting : null;
  if (word === "off" && /^deepseek-v4\.1-flash-/.test(engine.model || "") && (drafted || mtp !== "off")) return "";
  if (word === "off" && engine.drafter_on === true && mtp !== "off") return null;
  return word;
}
