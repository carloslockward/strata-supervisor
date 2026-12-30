import test from "node:test";
import assert from "node:assert/strict";
import { ownFileNames } from "../../app/frontend/js/catalog.js";

test("a build's own file, also under the newer name of Inkling's SQ-20", () => {
  const row = (model, ...names) => ({ model, files: names.map((name) => ({ name })), old_files: [] });
  assert.deepEqual(ownFileNames(row("SQ-20", "Inkling-2-Mini-SQv2-20.strata", "dflash2.safetensors")), ["Inkling-2-Mini-SQv2-20.strata"]);
  assert.deepEqual(ownFileNames(row("SQ-10", "Inkling-2-Mini-SQ-10.strata", "Inkling-2-Mini-Vision-v2.strata")), ["Inkling-2-Mini-SQ-10.strata"]);
  assert.deepEqual(ownFileNames(row("UD-IQ3_XXS", "Q-UD-IQ3_XXS-00001-of-00002.gguf")), ["Q-UD-IQ3_XXS-00001-of-00002.gguf"]);
});
