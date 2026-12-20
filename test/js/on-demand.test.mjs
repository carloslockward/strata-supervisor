// The on-demand line of the Loaded model card: node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { onDemandText } from "../../app/frontend/js/model-state.js";

const now = 1_700_000_000;

test("nothing is shown while the mode is off or nothing is loaded", () => {
  assert.equal(onDemandText(undefined, now), null);
  assert.equal(onDemandText({ enabled: false }, now), null);
  assert.equal(onDemandText({ enabled: true, phase: "stopped" }, now), null);
});

test("an idle model counts down to its unload", () => {
  const od = { enabled: true, phase: "ready", leases: 0, expires_at: now + 300, idle_unload: true };
  assert.equal(onDemandText(od, now), "Unloads in 5 min when unused.");
  assert.equal(onDemandText({ ...od, expires_at: now + 45 }, now), "Unloads in 45 s when unused.");
  assert.equal(onDemandText({ ...od, expires_at: now - 10 }, now), "Unloads in 0 s when unused.");
});

test("requests in use are counted, and a model kept forever says so", () => {
  const od = { enabled: true, phase: "ready", leases: 2, expires_at: null, idle_unload: true };
  assert.equal(onDemandText(od, now), "In use by 2 API requests.");
  assert.equal(onDemandText({ ...od, leases: 1 }, now), "In use by 1 API request.");
  assert.equal(onDemandText({ ...od, leases: 0, idle_unload: false }, now), "Stays loaded until unloaded (IDLE_UNLOAD is off).");
});

test("a load shows the API requests waiting for it, and nothing when none wait", () => {
  assert.equal(onDemandText({ enabled: true, phase: "loading", queued: 3 }, now), "3 API requests waiting for this load.");
  assert.equal(onDemandText({ enabled: true, phase: "loading", queued: 1 }, now), "1 API request waiting for this load.");
  assert.equal(onDemandText({ enabled: true, phase: "loading", queued: 0 }, now), null);
  assert.equal(onDemandText({ enabled: true, phase: "unloading" }, now), "Unloading.");
});
