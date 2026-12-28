"""Live figures of the loaded model, from Strata's `GET /metrics` (the dashboard's live card).

Strata's server answers `/metrics` on its own port as JSON (`terminal/serve/server.py` `Service.metrics()`, Strata
0.2.24): `engine` (the engine's info: model file, context, parallel, KV format, ...), `live` (state, phase, tokens,
speed, queue), `requests` (the last ones, newest first), `totals`, `conversation_cache`, `hardware`, `history`, `time`.
With an API key set it needs the key. The supervisor asks it only while a model is ready and passes on a small part:
no hardware figures (temperature, power, fan and so on are not wanted, AI/DESIGN.md section 5). Keys an engine does
not fill stay None; the page leaves them out.
"""

from __future__ import annotations

import http.client
import json

TIMEOUT_S = 2.0

# Drafter and expert figures (dashboard tiles Drafter and Experts, 2026-12-13): which engine fills which is up to the
# engine (Strata's server.py reads them from its INFO expert_slots= and DONE lines); keys it does not fill stay None.
ENGINE_KEYS = ("model", "max_context", "parallel", "kv_dtype", "drafting", "drafting_note", "engine",
               "expert_slots", "experts", "expert_cache_mib")
LIVE_KEYS = ("state", "phase", "queued", "waiting", "running", "parallel", "prompt_tokens", "prompt_read",
             "prompt_total", "generated", "max_tokens", "elapsed_s", "tok_s", "tok_s_mean", "prefill_tok_s_mean", "reused")
LAST_KEYS = ("time", "duration_s", "finish", "prompt_tokens", "reused", "output_tokens", "decode_tok_s", "prompt_ms",
             "drafts_offered", "drafts_accepted", "hit_rate", "pcie_share", "ram_blobs", "file_blobs", "file_mb")
TOTAL_KEYS = ("since", "requests", "prompt_tokens", "output_tokens", "drafts_offered", "drafts_accepted")


class MetricsError(RuntimeError):
    """/metrics could not be read; the text says why."""


def fetch(port: int, api_key: str | None, host: str = "127.0.0.1", timeout: float = TIMEOUT_S) -> dict:
    """Strata's /metrics as a dict. Raises MetricsError when it does not answer or answers no JSON object."""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", "/metrics", headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
        resp = conn.getresponse()
        body = resp.read()
    except (OSError, http.client.HTTPException) as exc:
        raise MetricsError(f"Strata's /metrics on port {port} did not answer ({exc}).") from exc
    finally:
        conn.close()
    if resp.status != 200:
        raise MetricsError(f"Strata's /metrics on port {port} answered HTTP {resp.status}.")
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise MetricsError(f"Strata's /metrics on port {port} sent no JSON.") from exc
    if not isinstance(data, dict):
        raise MetricsError(f"Strata's /metrics on port {port} sent no JSON object.")
    return data


def _pick(source: object, keys: tuple[str, ...]) -> dict:
    source = source if isinstance(source, dict) else {}
    return {k: source.get(k) for k in keys}


def _number(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _drafter_on(engine: object) -> bool | None:
    """Whether the engine itself says that it drafts, for the two families where Strata's word `engine.drafting` is always
    "off"; None for every other engine. NemoChonk (seen in 0.2.42): `engine.nemochonk.drafting.on`, from its INFO line
    mtp=0|1. Hy4.1-Flash (seen in 0.2.44): `engine.drafter` names the drafter ("dfly2.1"); whether it does so with
    drafting off too is not known, so the page looks at the config as well (js/drafter.js)."""
    if isinstance(engine, dict) and engine.get("arch") == "hy4flash":
        name = engine.get("drafter")
        return True if isinstance(name, str) and name not in ("", "none", "off") else None
    for key in ("nemochonk", "drafting"):
        engine = engine.get(key) if isinstance(engine, dict) else None
    on = engine.get("on") if isinstance(engine, dict) else None
    return on if isinstance(on, bool) else None


def summary(data: dict) -> dict:
    """The part of /metrics the live card shows, plus how much of the context is in use.

    Context in use: while a request runs, its prompt and what it generated so far; otherwise the last request's
    tokens in and out (with several requests at once this is the one Strata reports in `live`).
    """
    live = _pick(data.get("live"), LIVE_KEYS)
    requests = data.get("requests") if isinstance(data.get("requests"), list) else []
    last = _pick(requests[0], LAST_KEYS) if requests else None
    busy = live["state"] in ("reading", "generating")
    if busy:
        used = _number(live["prompt_tokens"] or live["prompt_total"]) + _number(live["generated"])
    elif last:
        used = _number(last["prompt_tokens"]) + _number(last["output_tokens"])
    else:
        used = 0
    return {
        "engine": {**_pick(data.get("engine"), ENGINE_KEYS), "drafter_on": _drafter_on(data.get("engine"))},
        "live": live,
        "last": last,
        "totals": _pick(data.get("totals"), TOTAL_KEYS),
        "context_used": used,
        "time": data.get("time"),
    }
