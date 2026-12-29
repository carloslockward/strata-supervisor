// Who says a message: the part the page shows in italics.   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
globalThis.document ??= { addEventListener() {}, getElementById: () => null, querySelector: () => null };
globalThis.window ??= { addEventListener() {} };
const { senderOf } = await import("../../app/frontend/js/dom.js");

test("the sender of a message, for Strata and for the Supervisor", () => {
  assert.deepEqual(senderOf("Strata info: 2.0 of 8.0 GB"), ["Strata info:", " 2.0 of 8.0 GB"]);
  assert.deepEqual(senderOf("Strata Supervisor error: a: b"), ["Strata Supervisor error:", " a: b"]);
  assert.equal(senderOf("Strata information: x"), null);
  assert.equal(senderOf("see Strata info: x"), null);        // only at the start
});
