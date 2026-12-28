"""Tests for the live figures from Strata's /metrics (strata/metrics.py). Run: python3 -m unittest discover -s test/python"""

from __future__ import annotations

import json
import socket
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "backend"))

from strata_webui.strata import metrics  # noqa: E402

# Shapes as Strata 0.2.24 sent them for Inkling-2-Mini (gguf-orca-inkling) on 2026-12-04, shortened.
IDLE = {
    "engine": {"model": "Inkling-2-Mini-abliterated-Mix-16G.gguf", "max_context": 32768, "parallel": 64,
               "kv_dtype": "fp16", "drafting": "off", "engine": "strata-inkling-0.1.73", "layers": 24},
    "live": {"state": "idle", "queued": 0, "phase": None, "prompt_tokens": None, "generated": None, "tok_s": None,
             "parallel": 3, "running": 0, "waiting": 0, "slots": []},
    "requests": [{"id": "a", "time": 1796396140.1, "duration_s": 9.6, "finish": "stop", "prompt_tokens": 28,
                  "output_tokens": 600, "decode_tok_s": 62.8, "prompt_ms": 480.0}],
    "totals": {"since": 1796396140.0, "requests": 1, "prompt_tokens": 28, "output_tokens": 600},
    "hardware": {"gpu_temp": [55]}, "history": {"tok_s": [0.0]}, "time": 1796396156.5,
}
BUSY = {**IDLE, "live": {**IDLE["live"], "state": "generating", "phase": "answering", "prompt_tokens": 28,
                         "generated": 181, "max_tokens": 600, "tok_s": 65.7, "running": 1}}


class SummaryTest(unittest.TestCase):
    def test_idle_uses_last_request_for_context(self) -> None:
        s = metrics.summary(IDLE)
        self.assertEqual(s["context_used"], 628)
        self.assertEqual(s["engine"]["max_context"], 32768)
        self.assertEqual(s["last"]["decode_tok_s"], 62.8)
        self.assertNotIn("hardware", s)

    def test_busy_uses_running_request(self) -> None:
        s = metrics.summary(BUSY)
        self.assertEqual(s["context_used"], 28 + 181)
        self.assertEqual(s["live"]["phase"], "answering")

    def test_drafter_and_expert_figures(self) -> None:
        # keys as Strata 0.2.29 sent them for Inkling (drafts, note) and as server.py names the expert ones
        data = {**IDLE,
                "engine": {**IDLE["engine"], "drafting": "dflash2", "expert_slots": 2048, "expert_cache_mib": 8090,
                           "drafting_note": "Drafting on: a 128-token probe on this card measured 1.25x with drafting"
                                            " (code 1.60x, chat 0.97x) (plain decoding 92 tok/s); it needs 1.10x."},
                "requests": [{**IDLE["requests"][0], "drafts_offered": 128, "drafts_accepted": 57, "hit_rate": 0.964,
                              "pcie_share": 0.021, "ram_blobs": 312, "file_blobs": 18, "file_mb": 1230.0}],
                "totals": {**IDLE["totals"], "drafts_offered": 1840, "drafts_accepted": 802}}
        s = metrics.summary(data)
        self.assertEqual((s["last"]["drafts_offered"], s["last"]["drafts_accepted"]), (128, 57))
        self.assertEqual((s["last"]["hit_rate"], s["last"]["pcie_share"]), (0.964, 0.021))
        self.assertEqual((s["last"]["ram_blobs"], s["last"]["file_blobs"], s["last"]["file_mb"]), (312, 18, 1230.0))
        self.assertEqual((s["engine"]["expert_slots"], s["engine"]["expert_cache_mib"]), (2048, 8090))
        self.assertIsNone(s["engine"]["experts"])
        self.assertIsNone(s["engine"]["drafter_on"])            # only NemoChonk's engine says it (Strata 0.2.42)
        for on in (True, False):
            nemo = {**IDLE, "engine": {**IDLE["engine"], "nemochonk": {"drafting": {"on": on, "acceptance": None}}}}
            self.assertIs(metrics.summary(nemo)["engine"]["drafter_on"], on)
        for name, on in (("dfly2.1", True), ("none", None), (None, None)):   # Hy4.1-Flash (Strata 0.2.44)
            hy41 = {**IDLE, "engine": {**IDLE["engine"], "arch": "hy4flash", "drafter": name, "drafting": "off"}}
            self.assertIs(metrics.summary(hy41)["engine"]["drafter_on"], on)
        self.assertTrue(s["engine"]["drafting_note"].startswith("Drafting on:"))
        self.assertEqual((s["totals"]["drafts_offered"], s["totals"]["drafts_accepted"]), (1840, 802))

    def test_missing_parts_stay_none(self) -> None:
        s = metrics.summary({"live": "nonsense"})
        self.assertIsNone(s["live"]["state"])
        self.assertIsNone(s["last"])
        self.assertEqual(s["context_used"], 0)


class FetchTest(unittest.TestCase):
    def serve(self, status: int, body: bytes) -> int:
        seen = self.seen = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                seen["path"], seen["auth"] = self.path, self.headers.get("Authorization")
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1]

    def test_sends_key_and_reads_json(self) -> None:
        port = self.serve(200, json.dumps(IDLE).encode())
        self.assertEqual(metrics.fetch(port, "secret")["engine"]["parallel"], 64)
        self.assertEqual(self.seen, {"path": "/metrics", "auth": "Bearer secret"})

    def test_http_error(self) -> None:
        port = self.serve(401, b'{"error": {}}')
        with self.assertRaisesRegex(metrics.MetricsError, "HTTP 401"):
            metrics.fetch(port, None)

    def test_no_server(self) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with self.assertRaisesRegex(metrics.MetricsError, "did not answer"):
            metrics.fetch(port, None, timeout=0.5)


if __name__ == "__main__":
    unittest.main()
