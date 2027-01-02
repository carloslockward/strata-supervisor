// How disks are shown (js/disks.js). Run: node --test test/js
import test from "node:test";
import assert from "node:assert/strict";
import { diskLabel, diskName, diskSize, loadText, speedPct, speedText } from "../../app/frontend/js/disks.js";

test("sizes as disks are sold", () => {
  assert.equal(diskSize(1000204886016), "1 TB");
  assert.equal(diskSize(1920383410176), "1.9 TB");
  assert.equal(diskSize(500107862016), "500 GB");
});

test("speeds, also before the first figure", () => {
  assert.equal(speedText(null), "…");
  assert.equal(speedText(0), "0 MB/s");
  assert.equal(speedText(2_340_000), "2.3 MB/s");
  assert.equal(speedText(312_400_000), "312 MB/s");
  assert.equal(loadText({ busy_pct: null }), "…");
  assert.equal(loadText({ busy_pct: 41.6 }), "42 %");
});

test("speed bars against the highest speed seen", () => {
  assert.equal(speedPct(50e6, { peak_bps: 200e6 }), 25);
  assert.equal(speedPct(null, { peak_bps: 200e6 }), 0);
});

test("names, with and without a model", () => {
  const disk = { id: "x", device: "sda", model: "SSD PLUS", size_bytes: 1e12, kind: "SSD" };
  assert.equal(diskLabel(disk), "SSD PLUS · 1 TB · SSD · sda");
  assert.equal(diskLabel({ ...disk, model: null }), "1 TB · SSD · sda");
  assert.equal(diskName({ id: "naa.1", found: false }), "naa.1");
});
