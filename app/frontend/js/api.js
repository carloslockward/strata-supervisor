// Requests to this container's own API (web/server.py).
import { state } from "./state.js";

export async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let response;
  try {
    response = await fetch(path, opts);
  } catch (e) {
    // No answer at all (container stopped, network gone), as opposed to a refusal or a bug in this page: tick()
    // marks the tab offline only for this.
    const err = new Error("Strata Supervisor error: the web UI is not reachable.");
    err.offline = true;
    throw err;
  }
  let data = {};
  try { data = await response.json(); } catch (e) { /* empty body */ }
  // The server tags its refusals itself (core/messages.py); a reply without a text is the supervisor's too.
  if (!response.ok) throw new Error(data.error || `Strata Supervisor error: HTTP ${response.status}`);
  return data;
}

/** Configs and Strata's list. `fresh`: ask Strata again first (the views that show what is on disk, main.js route()). */
export async function refreshModels(fresh) {
  try { state.models = await api(fresh ? "/api/models?fresh=1" : "/api/models"); } catch (e) { console.error(e); }
}

// The API key for the test chat, read once per page load.
let apiKey = null;
export async function chatKey() {
  if (apiKey === null) apiKey = (await api("/api/key", {})).api_key || "";
  return apiKey;
}
