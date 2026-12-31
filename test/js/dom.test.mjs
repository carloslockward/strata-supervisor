// Who says a message: the part the page shows in italics.   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
globalThis.document ??= { addEventListener() {}, getElementById: () => null, querySelector: () => null };
globalThis.window ??= { addEventListener() {} };
const { textMatches, senderOf } = await import("../../app/frontend/js/dom.js");

test("the sender of a message, for Strata and for the Supervisor", () => {
  assert.deepEqual(senderOf("Strata info: 2.0 of 8.0 GB"), ["Strata info:", " 2.0 of 8.0 GB"]);
  assert.deepEqual(senderOf("Strata Supervisor error: a: b"), ["Strata Supervisor error:", " a: b"]);
  assert.deepEqual(senderOf("Strata Supervisor warning: a"), ["Strata Supervisor warning:", " a"]);
  assert.equal(senderOf("Strata information: x"), null);
  assert.equal(senderOf("see Strata info: x"), null);        // only at the start
});

test("the search over configs", () => {
  assert.equal(textMatches("qwen4-iq3-128k", ""), true);          // nothing typed: every config
  assert.equal(textMatches("qwen4-iq3-128k", "IQ3"), true);
  assert.equal(textMatches("qwen4-iq3-128k", "128k qwen"), true); // words in any order
  assert.equal(textMatches("qwen4-iq3-128k", "qwen ling"), false);
});
