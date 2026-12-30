// The chat's waiting line until the first word of an answer (js/pages/chat.js).
//   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { contextFill, waitText } from "../../app/frontend/js/pages/chat.js";

test("the waiting line shows the running time, and the picture sentence only with a picture", () => {
  assert.equal(waitText(0, 2900, true), "…");
  assert.equal(waitText(0, 3000, false), "Strata Supervisor info: Waiting for the answer, 0:03.");
  assert.equal(waitText(0, 84000, true),
    "Strata Supervisor info: Waiting for the answer, 1:24. Reading a picture can take minutes when the CPU does it.");
  assert.equal(waitText(undefined, 5000, true), "…");
});

test("the context ring: its text, and its colour at 50 and 75 %", () => {
  assert.deepEqual(contextFill(0, 32768), { pct: 0, level: "ok", text: "0 tokens used / 32,768 tokens context (0 %)" });
  assert.equal(contextFill(278, 32768).text, "278 tokens used / 32,768 tokens context (under 1 %)");
  assert.deepEqual([500, 501, 750, 751, 1200].map((n) => contextFill(n, 1000).level), ["ok", "warn", "warn", "bad", "bad"]);
  assert.equal(contextFill(1200, 1000).pct, 100);
});
