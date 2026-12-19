// Plain words for Strata's chat errors that say little to a person. Strata's text stays as it is (shown as
// "Strata error: …"); the line made here goes below it, tagged as the supervisor's own (user, 2026-12-19). Matched by
// Strata's wording, so a line never shows once Strata stops sending that error. No DOM here (test/js).

const EXPLAINED = [
  // NemoChonk-Nano-95B-A7B, Strata 0.2.35 (engine strata-nemochonk 0.1.85, seen on an RX 7900 XTX): every request
  // with a picture ends with "image_token_count 1 placeholders vs N image tokens"; the same on Strata's own port.
  [/image_token_count \d+ placeholders vs \d+ image tokens/,
    "Strata Supervisor info: Strata could not read the picture: its engine counted the picture's tokens differently "
    + "than the request (a known problem of NemoChonk-Nano-95B-A7B in Strata 0.2.35). Text without pictures works."],
];

/** The supervisor's line for a chat error, or "" when there is none. */
export function explainChatError(message) {
  const hit = EXPLAINED.find(([re]) => re.test(String(message || "")));
  return hit ? hit[1] : "";
}
