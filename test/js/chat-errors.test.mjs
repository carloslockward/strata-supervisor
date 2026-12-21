// The supervisor's plain words under Strata's chat errors: node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { explainChatError } from "../../app/frontend/js/chat-errors.js";

test("no line for errors without an entry (Strata 0.2.36 fixed NemoChonk's picture error)", () => {
  assert.equal(explainChatError("Strata error: image_token_count 1 placeholders vs 361 image tokens"), "");
  assert.equal(explainChatError("Strata error: There is no model nope."), "");
  assert.equal(explainChatError(""), "");
  assert.equal(explainChatError(undefined), "");
});
