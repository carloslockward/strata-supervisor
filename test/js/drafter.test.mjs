// Strata's drafter note for the dashboard's Drafter tile (js/drafter.js).
//   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { draftingWord, parseDraftingNote, probeLine } from "../../app/frontend/js/drafter.js";

// as Strata 0.2.29 sent it for test-inkling-sq10 on 2026-12-13
const ON = "Drafting on: a 128-token probe on this card measured 1.25x with drafting (code 1.60x, chat 0.97x) (plain decoding 92 tok/s); it needs 1.10x.";

test("Inkling's probe sentence gives its figures", () => {
  const p = parseDraftingNote(ON);
  assert.deepEqual(p, { on: true, tokens: 128, gain: "1.25", parts: "code 1.60x, chat 0.97x", plainTps: 92, need: "1.10" });
  assert.equal(probeLine(p), "1.25x with drafting (code 1.60x, chat 0.97x), needs 1.10x");
});

test("off and without the plain speed", () => {
  const p = parseDraftingNote("Drafting off: a 128-token probe on this card measured 0.95x with drafting (code 1.02x, chat 0.88x); it needs 1.10x.");
  assert.equal(p.on, false);
  assert.equal(p.plainTps, null);
});

test("any other text stays as it is (null)", () => {
  assert.equal(parseDraftingNote(ON + " This was measured for another placement and will be measured again."), null);
  assert.equal(parseDraftingNote("DFlash2 is single-slot; drafting with the MTP instead."), null);
  assert.equal(parseDraftingNote(""), null);
  assert.equal(parseDraftingNote(null), null);
});

test("Muse-Glimmer's fixed word off does not say its drafter is off", () => {
  const glimmer = { model: "glimmer-gsq-rco-iq3_s", drafting: "off" };
  assert.equal(draftingWord(glimmer, "", true), "");
  assert.equal(draftingWord(glimmer, "", false), "");
  assert.equal(draftingWord(glimmer, "off", false), "off");
  assert.equal(draftingWord({ model: "Inkling-2-Mini", drafting: "off" }, "", false), "off");
  assert.equal(draftingWord({ model: "x", drafting: "dflash2" }, "", true), "dflash2");
  assert.equal(draftingWord({ model: "x", drafting: null }, "", false), null);
});
