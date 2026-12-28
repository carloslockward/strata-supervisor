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

test("DeepSeek's fixed word off does not say its drafter is off", () => {
  const deepseek = { model: "deepseek-v4.1-flash-gsq-rco-iq1_s", drafting: "off" };
  assert.equal(draftingWord(deepseek, "", true), "");
  assert.equal(draftingWord(deepseek, "", false), "");
  assert.equal(draftingWord(deepseek, "off", false), "off");
  // NemoChonk (seen with Strata 0.2.42): the word is always "off"; the engine's own drafter_on says whether it is right
  const nemo = (on) => ({ model: "nemochonk-gsq-rco-iq2_xxs", drafting: "off", drafter_on: on });
  assert.equal(draftingWord(nemo(true), "", false), null);
  assert.equal(draftingWord(nemo(false), "", false), "off");
  assert.equal(draftingWord(nemo(null), "", false), "off");
  // Hy4.1-Flash (seen with Strata 0.2.44): the same, unless the config turns drafting off
  const hy41 = { model: "Hy4.1-flash-IQ2_CH-00001-of-00002.gguf", drafting: "off", drafter_on: true };
  assert.equal(draftingWord(hy41, "", false), null);
  assert.equal(draftingWord(hy41, "off", false), "off");
  // Muse-Glimmer: since Strata 0.2.42 its word is right, "dflash2" with the drafter and "off" without
  assert.equal(draftingWord({ model: "glimmer-gsq-rco-iq3_s", drafting: "dflash2" }, "", true), "dflash2");
  assert.equal(draftingWord({ model: "glimmer-gsq-rco-iq3_s", drafting: "off" }, "", false), "off");
  assert.equal(draftingWord({ model: "Inkling-2-Mini", drafting: "off" }, "", false), "off");
  assert.equal(draftingWord({ model: "x", drafting: "dflash2" }, "", true), "dflash2");
  assert.equal(draftingWord({ model: "x", drafting: null }, "", false), null);
});
