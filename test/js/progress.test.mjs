// The progress lines of a running load: Strata's own and the Supervisor's count of the build's files.
//   node --test test/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { state } from "../../app/frontend/js/state.js";
import { progressOf, trackDownload, ownDownload, stateText, taggedLine, loadedNote } from "../../app/frontend/js/model-state.js";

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

test("Strata's line is tagged as Strata's, ours keeps its tag", () => {
  assert.equal(taggedLine("Loading the model… 45 s"), "Strata info: Loading the model… 45 s");
  assert.equal(taggedLine("Strata Supervisor info: x"), "Strata Supervisor info: x");
});

test("a big build shows its own count from the start: Strata's line moves only every 10 %", () => {
  const lines = ["Downloading the model files: 0.0 of 223.5 GB"];
  const big = (bytes, extra) => { state.status = { model: { download: { bytes, total_bytes: 223.5e9, ...extra } } }; state.activeLaunch = lines; };
  big(4.8e9, { exact: true });                                     // no growth needed: big pieces take longer than 15 s
  assert.equal(ownDownload().text, "Strata Supervisor info: all files of this build: 4.80 of 223.50 GB");
  big(4.8e9, {});
  assert.equal(ownDownload(), null, "a folder's size is not exact while Strata writes with holes");
  big(4.8e9, { exact: true });
  state.activeLaunch = ["Loading the model into memory"];
  assert.equal(ownDownload(), null, "no download any more");
  state.activeLaunch = ["The model files are on this computer; checking them"];   // Strata's line while the Engram table loads
  big(124e9, { exact: true, writing: true });
  assert.match(ownDownload().text, /124\.00 of 223\.50 GB$/);
  assert.equal(stateText("loading"), "loading (downloading)");
});

test("from 10 GB on the own count shows beside Strata's line, below only where it adds something", () => {
  const at = (total) => { state.status = { model: { download: { bytes: 5e9, total_bytes: total, exact: true } } };
    state.activeLaunch = ["Downloading the model files: 2.4 of 9.9 GB"]; return ownDownload(); };
  assert.match(at(23.75e9).text, /5\.00 of 23\.75 GB$/);        // Qwen3.6
  assert.equal(at(9.9e9), null);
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

test("the question before a download says when the settings hold it back", () => {
  const ask = (held_back, active, waits) => {
    state.status = { model: { active, state: active ? "ready" : "stopped" }, downloads: { held_back } };
    return loadedNote(waits);
  };
  assert.equal(ask(null, null), "");
  assert.match(ask(null, "m1"), /m1 is loaded and keeps running/);
  assert.equal(ask("waiting: downloads run from 22:00 to 06:00", null),
    "\n\nIt does not start yet, because of the settings for downloads (downloads run from 22:00 to 06:00).");
  assert.doesNotMatch(ask("waiting: m1 is loaded", "m1"), /answer more slowly/);
  assert.match(ask("waiting: m1 is loaded", "m1", true), /after you have unloaded it/);
});
