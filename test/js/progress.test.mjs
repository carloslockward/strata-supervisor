// The progress lines of a running load: Strata's own and the Supervisor's count of the build's files.
//   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { state } from "../../app/frontend/js/state.js";
import { progressOf, trackDownload, ownDownload, stateText } from "../../app/frontend/js/model-state.js";

const poll = (bytes, total, lines) => {
  state.status = { model: { download: bytes === null ? null : { bytes, total_bytes: total } } };
  state.activeLaunch = lines;
  trackDownload();
};

test("Strata's download line gives text and percentage", () => {
  const p = progressOf(["Downloading the model files: 2.0 of 8.0 GB"]);
  assert.equal(p.pct, 25);
  assert.equal(progressOf(["Starting the engine"]).pct, null);
  assert.ok(Math.abs(progressOf(["Downloading the picture reader: 10.6 of 11.1 GB"]).pct - (100 * 10.6) / 11.1) < 1e-9);
});

test("own count shows while the drafter loads behind Strata's full bar", () => {
  const full = ["Downloading the model files: 8.4 of 8.4 GB"];
  poll(8.4e9, 8.95e9, full);
  assert.equal(ownDownload(), null, "first poll: no growth seen yet");
  poll(8.6e9, 8.95e9, full);
  const own = ownDownload();
  assert.match(own.text, /^Strata Supervisor info: all files of this build: 8\.60 of 8\.95 GB$/);
  assert.ok(Math.abs(own.pct - (100 * 8.6) / 8.95) < 1e-9);
});

test("own count stays hidden where Strata's bar still moves or all files are there", () => {
  poll(1e9, 9e9, []);
  poll(2e9, 9e9, ["Downloading the model files: 2.0 of 8.4 GB"]);
  assert.equal(ownDownload(), null, "Strata's own figure below 99.5 %");
  poll(3e9, 9e9, ["Downloading the picture reader: 10.6 of 11.1 GB"]);
  assert.equal(ownDownload(), null, "the picture reader has Strata's own bar");
  poll(9e9, 9e9, ["Downloading the model files: 8.4 of 8.4 GB"]);
  assert.equal(ownDownload(), null, "every file whole");
  poll(null, 0, []);
  assert.equal(ownDownload(), null, "no count (own GGUF files, unknown version)");
});

test("the badge says downloading between two of Strata's 5 s piece lists", () => {
  poll(15.0e9, 17.1e9, ["Saving the model's settings"]);
  poll(15.5e9, 17.1e9, ["Saving the model's settings"]);
  poll(15.5e9, 17.1e9, ["Saving the model's settings"]);   // no growth at this poll
  assert.equal(stateText("loading"), "loading (downloading)");
  poll(17.1e9, 17.1e9, ["Starting the engine"]);
  poll(17.1e9, 17.1e9, ["Starting the engine"]);
  assert.equal(stateText("loading"), "loading");
});
