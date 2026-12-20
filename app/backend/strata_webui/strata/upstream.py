"""Plain calls from the supervisor to Strata's own API on its port inside the container (127.0.0.1)."""

from __future__ import annotations

import http.client
import json


class UpstreamError(Exception):
    """Strata did not answer usably (not listening, an error status, or no JSON)."""


def get_json(port: int, api_key: str | None, path: str, timeout_s: float = 3.0, host: str = "127.0.0.1") -> object:
    conn = http.client.HTTPConnection(host, port, timeout=timeout_s)
    try:
        conn.request("GET", path, headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
        response = conn.getresponse()
        body = response.read()
    except (OSError, http.client.HTTPException) as exc:
        raise UpstreamError(f"Strata does not answer on port {port} ({exc}).") from exc
    finally:
        conn.close()
    if response.status != 200:
        raise UpstreamError(f"Strata answered HTTP {response.status} for {path}.")
    try:
        return json.loads(body)
    except ValueError as exc:
        raise UpstreamError(f"Strata sent no JSON for {path}.") from exc
