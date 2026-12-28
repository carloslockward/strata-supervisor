import test from "node:test";
import assert from "node:assert/strict";
import { runningCount } from "../../app/frontend/js/units.js";

test("requests running now, also for an engine without slots (running null)", () => {
  assert.equal(runningCount({ state: "generating", running: null }), 1);
  assert.equal(runningCount({ state: "reading", running: null }), 1);
  assert.equal(runningCount({ state: "idle", running: null }), 0);
  assert.equal(runningCount({ state: "unloaded" }), 0);
  assert.equal(runningCount({ state: "generating", running: 3 }), 3);
  assert.equal(runningCount({ state: "idle", running: 0 }), 0);
});
