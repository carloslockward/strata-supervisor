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
