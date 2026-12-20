"""The model list and names of the on-demand API (web/server.py serves them when ON_DEMAND=1).

The shapes are llama.cpp's router mode (GET /v1/models with a status per model, POST /models/load and
/models/unload), which is what OpenWebUI's "llama.cpp" connection type reads: it shows the loaded model with a
dot and offers Eject. Loading and unloading themselves are in strata/scheduler.py.

Names: the configured model names, as the web UI shows them. Strata's own id for the loaded model (from its
/v1/models, e.g. "qwen4-35b-a3b-...") is accepted too, so a client that remembered it keeps working.
"""

from __future__ import annotations

import hmac
import time
from dataclasses import dataclass
from typing import Mapping

from ..strata import upstream
from ..strata.scheduler import LoadBlocked, NotDownloaded, NotFound

SERVED_TTL_S = 60.0
OWNER = "strata-supervisor"


def given_key(headers: Mapping[str, str]) -> str:
    """The key a client sent: `Authorization: Bearer` or `x-api-key`, as Strata reads it."""
    auth = headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return headers.get("x-api-key") or ""


def authorized(headers: Mapping[str, str], key: str | None) -> bool:
    if not key:
        return True  # no key set: the same as Strata's own check
    return hmac.compare_digest(given_key(headers).encode(), key.encode())


def served_entry(app, name: str) -> dict | None:
    """Strata's entry for the loaded model `name` (its id, context length). Read at most once a minute; None when
    Strata does not answer."""
    hit = app.served_cache.get(name)
    now = time.monotonic()
    if hit is not None and now - hit[0] < SERVED_TTL_S:
        return hit[1]
    try:
        data = upstream.get_json(app.report.port, app.report.api_key, "/v1/models")
    except upstream.UpstreamError:
        return None
    entries = data.get("data") if isinstance(data, dict) else None
    entry = entries[0] if isinstance(entries, list) and entries and isinstance(entries[0], dict) else None
    if entry is not None:
        app.served_cache.clear()
        app.served_cache[name] = (now, entry)
    return entry


def served_id(app, name: str) -> str | None:
    entry = served_entry(app, name)
    served = entry.get("id") if entry else None
    return served if isinstance(served, str) and served else None


def _created(app, name: str) -> int:
    try:
        return int(app.store.path_of(name).stat().st_mtime)
    except OSError:
        return 0


def _entry(app, name: str, state: dict) -> dict:
    status = app.on_demand.model_status(name)
    entry: dict = {"id": name, "object": "model", "created": _created(app, name), "owned_by": OWNER, "status": status}
    if status["value"] == "loaded":
        served = served_entry(app, name) or {}
        for key in ("context_length", "architecture", "meta"):
            if key in served:
                entry[key] = served[key]
        if served.get("id"):
            entry["served_as"] = served["id"]
        if state.get("active") == name and state.get("expires_at") is not None:
            entry["expires_at"] = state["expires_at"]
    return entry


def listing(app) -> dict:
    """GET /v1/models and GET /models: every configured model, with its status."""
    state = app.on_demand.state()
    return {"object": "list", "data": [_entry(app, name, state) for name in app.store.names()]}


def retrieve(app, name: str) -> dict:
    """GET /v1/models/<id>."""
    names = app.store.names()
    if name not in names:
        raise NotFound(f"No model called '{name}'.")
    return _entry(app, name, app.on_demand.state())


def _no_match(requested: str, names: list[str]) -> NotFound:
    listed = ", ".join(names) if names else "none"
    return NotFound(f"No model called '{requested}'. The configured models are: {listed}.")


def resolve_config(app, requested: str) -> str:
    """The configured model a load or unload names: exact, or the same name without regard to case."""
    names = app.store.names()
    if requested in names:
        return requested
    folded = [name for name in names if name.lower() == requested.lower()]
    if len(folded) == 1:
        return folded[0]
    if folded:
        raise NotFound(f"'{requested}' matches more than one model ({', '.join(folded)}). Use the exact name.")
    raise _no_match(requested, names)


@dataclass(frozen=True)
class Target:
    name: str
    # True: the name is not a configured model, but a model serves and Strata decides on the name (its own rules).
    passthrough: bool = False


def resolve(app, requested: str) -> Target:
    """Which model an inference request means. A name that matches nothing goes to the loaded model, as it does
    when the API port is used directly; with nothing loaded it is refused."""
    names = app.store.names()
    if requested in names or any(name.lower() == requested.lower() for name in names):
        return Target(resolve_config(app, requested))
    loaded = app.on_demand.loaded_name()
    if loaded is None:
        raise _no_match(requested, names)
    if requested == served_id(app, loaded):
        return Target(loaded)
    return Target(loaded, passthrough=True)


def check_loadable(app, name: str) -> None:
    if not app.report.can_load:
        raise LoadBlocked("The start checks failed, so loading is blocked. See the problems at the top of the web UI.")
    if not app.config_installed(name):
        raise NotDownloaded(f"{name} is not downloaded yet. Load it once from the web UI (Strata downloads the "
                            "files), then the API can load it.")
