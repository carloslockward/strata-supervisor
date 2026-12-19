// The supervisor's plain words under Strata's chat errors: node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { explainChatError } from "../../app/frontend/js/chat-errors.js";

test("NemoChonk's picture error gets a line of its own, other errors none", () => {
  const line = explainChatError("Strata error: image_token_count 1 placeholders vs 361 image tokens");
  assert.match(line, /^Strata Supervisor info: Strata could not read the picture/);
  assert.equal(explainChatError("Strata error: There is no model nope."), "");
  assert.equal(explainChatError(""), "");
  assert.equal(explainChatError(undefined), "");
});
