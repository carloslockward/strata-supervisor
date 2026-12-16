// What every page reads: the server's last answers and the page on screen. One object, because a module cannot
// reassign a binding another module imported. No DOM here, so the estimate modules load in Node for the tests.

export const state = {
  status: null,       // /api/status
  models: null,       // /api/models
  view: null,         // the current page: { update(), poll() } (both optional)
  activeLaunch: [],   // launch output of the active model, for the progress line
  idleVramUsed: {},   // VRAM other programs used on each card while no model was loaded (card index -> MiB)
  pendingLoad: null,  // the config whose Load was clicked and not answered yet: its button says "Loading…" at once
  pendingUnload: false, // the same for Unload (or Cancel): "Unloading…" at once
};

// One poll round (main.js, tick()). Registered by main.js, so a page can ask for fresh figures after a load or an
// unload without importing main.js.
let refresher = async () => {};
export function onRefresh(fn) { refresher = fn; }
export const refresh = () => refresher();

// Draw the frame and the page again from what is known, without asking the server (main.js registers it).
let redrawer = () => {};
export function onRedraw(fn) { redrawer = fn; }
export const redraw = () => redrawer();

/** The engine backend of this image ("cuda", "hip", …), from the start checks. */
export const backend = () => (state.status ? state.status.checks.backend : undefined);
