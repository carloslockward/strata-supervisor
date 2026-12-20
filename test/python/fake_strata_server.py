#!/usr/bin/env python3
"""Stands in for Strata's HTTP server in the on-demand tests. fake_strata.py starts it on the launch's port when a
model reaches `ready` with FAKE_SERVE=1, detached like Strata's own server (its own session, no pipes).

Argument: the port, the model's preset name, the state folder. The key is STRATA_LAUNCH_KEY (as Strata reads it).
Every request it receives is appended to served-<name>.log there, with the model named in the body and whether a
keep_alive field was still in it.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT, NAME, STATE = int(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
KEY = os.environ.get("STRATA_LAUNCH_KEY", "")
SERVED = f"served-{NAME}"
LOG = STATE / f"served-{NAME}.log"
lock = threading.Lock()
activity = {"in_flight": 0, "last_request_at": None}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def _authorized(self) -> bool:
        return not KEY or self.headers.get("Authorization", "") == f"Bearer {KEY}"

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if not self._authorized():
            self._json(401, {"error": {"type": "authentication_error", "message": "missing or wrong API key"}})
            return
        if self.path == "/v1/models":
            self._json(200, {"object": "list", "data": [{"id": SERVED, "object": "model",
                                                          "context_length": 4096, "status": {"value": "loaded"}}]})
        elif self.path == "/v1/status":
            with lock:
                snapshot = dict(activity)
            self._json(200, {"service": "strata", "model": SERVED, "activity": snapshot})
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not self._authorized():
            self._json(401, {"error": {"type": "authentication_error", "message": "missing or wrong API key"}})
            return
        with lock:
            activity["in_flight"] += 1
        try:
            data = json.loads(raw or b"{}")
            with LOG.open("a") as log:
                log.write(json.dumps({"path": self.path, "model": data.get("model"),
                                      "keep_alive": "keep_alive" in data}) + "\n")
            if self.path != "/v1/chat/completions":
                self._json(404, {"error": {"message": "not found"}})
                return
            if data.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")  # no length: the answer ends when the server closes
                self.end_headers()
                for piece in ("one", "two"):
                    self.wfile.write(f"data: {piece}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(0.2)
                self.close_connection = True
                return
            self._json(200, {"object": "chat.completion", "model": data.get("model"),
                             "choices": [{"index": 0, "message": {"role": "assistant",
                                                                 "content": f"answer from {NAME}"}}]})
        finally:
            with lock:
                activity["in_flight"] -= 1
                activity["last_request_at"] = int(time.time())


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    (STATE / f"serve-{NAME}.pid").write_text(str(os.getpid()))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
