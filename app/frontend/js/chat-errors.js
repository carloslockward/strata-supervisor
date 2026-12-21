// Plain words for Strata's chat errors that say little to a person. Strata's text stays as it is (shown as
// "Strata error: …"); the line made here goes below it, tagged as the supervisor's own (user, 2026-12-19). Matched by
// Strata's wording, so a line never shows once Strata stops sending that error. No DOM here (test/js).

// [Strata's wording as a regular expression, the supervisor's line]. Empty since Strata 0.2.36, which fixed the one
// entry (NemoChonk-Nano-95B-A7B's "image_token_count N placeholders vs M image tokens" of 0.2.35).
const EXPLAINED = [];

/** The supervisor's line for a chat error, or "" when there is none. */
export function explainChatError(message) {
  const hit = EXPLAINED.find(([re]) => re.test(String(message || "")));
  return hit ? hit[1] : "";
}
