// The chat's waiting line until the first word of an answer (js/pages/chat.js).
//   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { waitText } from "../../app/frontend/js/pages/chat.js";

test("the waiting line shows the running time, and the picture sentence only with a picture", () => {
  assert.equal(waitText(0, 2900, true), "…");
  assert.equal(waitText(0, 3000, false), "Strata Supervisor info: Waiting for the answer, 0:03.");
  assert.equal(waitText(0, 84000, true),
    "Strata Supervisor info: Waiting for the answer, 1:24. Reading a picture can take minutes when the CPU does it.");
  assert.equal(waitText(undefined, 5000, true), "…");
});
