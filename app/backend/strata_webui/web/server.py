"""The web UI: a small JSON API plus one static page on UI_PORT, and Strata's API under /v1 (web/proxy.py).

No login for now, LAN use only (IMPLEMENTATION.md, section 5, point 8). Protection against other web
pages in the browser instead: every change is a POST with a JSON body, and a browser's Origin must
match the Host. ALLOWED_HOSTS (comma separated) optionally limits the Host header against DNS
rebinding. Model control and the HTTP layer are kept apart, so a login can be added later.
Requests under /v1 skip these checks: they go on to Strata unchanged, and Strata checks them as it checks a
direct call (API key, Host, Origin), so a client that works on the API port works here as well.
"""

from __future__ import annotations

import json
import re
import select
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from ..core.messages import supervisor_error
from ..strata import model_config as mc
from ..strata import scheduler
from ..strata.launcher import LaunchError, check_model_name
from . import models_api, proxy, settings
from .api import GROUPS_FILE, AppState


# The page: app/frontend, next to app/backend, in the repo and in the image alike.
FRONTEND = Path(__file__).resolve().parents[3] / "frontend"

MAX_REQUEST_BODY = 256 * 1024

# The inference requests the on-demand mode schedules (they load the model they name). Other /v1 paths pass on.
INFERENCE_PATHS = frozenset({"/v1/chat/completions", "/v1/completions", "/v1/messages", "/v1/messages/count_tokens",
                             "/v1/responses", "/v1/embeddings"})
# How long POST /models/unload?wait=1 waits for the model to be gone.
UNLOAD_WAIT_S = 200.0

NAME_ROUTE = re.compile(r"/api/models/([^/]+)(?:/(load|plan|delete|rename|toml))?")

DOWNLOAD_ROUTE = re.compile(r"/api/downloads/(add|move|remove|hold|cancel|retry|pause|clear)")

LOG_ROUTE = re.compile(r"/api/logs/([^/]+)")
# The page's modules (app/frontend/js): lowercase names and folders only, so no "..", no hidden file, nothing but .js.
SETTINGS_TOML_ROUTE = re.compile(r"/api/settings/toml/(" + "|".join([*settings.FILES, GROUPS_FILE]) + ")")

JS_ROUTE = re.compile(r"/js/((?:[a-z0-9-]+/)*[a-z0-9-]+\.js)")


class _Handler(BaseHTTPRequestHandler):
    server_version = "strata-supervisor"
    protocol_version = "HTTP/1.1"
    app: AppState  # set on the subclass made by make_server
    api_port: int | None = None  # Strata's port inside the container (PORT); None: no /v1 on this port

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    # ---- plumbing

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self._send(status, body, "application/json")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if content_type.startswith("text/html"):
            # img-src data: for the test chat's pictures, which the page reads into data: URLs (js/pages/chat.js), and
            # for the offline tab icon the page builds from logo.svg (js/shell.js, setTabOffline)
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status: int, message: str) -> None:
        # Every refusal of the web UI's own API is the supervisor's (messages.py); Strata's messages reach the page
        # inside normal answers (status, plan, identify), tagged there.
        self._send_json(status, {"error": supervisor_error(message)})

    def _host_allowed(self) -> bool:
        allowed = self.app.allowed_hosts
        if not allowed:
            return True
        try:
            host = urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
        except ValueError:
            return False
        return host.lower() in allowed

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True  # not a browser request from another page (curl, scripts)
        parts = urlsplit(origin)
        return parts.scheme in ("http", "https") and parts.netloc.lower() == (self.headers.get("Host") or "").lower()

    def _read_json(self) -> dict | None:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            self._error(411, "Send a Content-Length.")
            return None
        raw = (self.headers.get("Content-Length") or "0").strip()
        if not raw.isdigit() or int(raw) > MAX_REQUEST_BODY:
            self.close_connection = True
            self._error(413, "The request body is missing a valid length or is too big.")
            return None
        body = self.rfile.read(int(raw)) if int(raw) else b""
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._error(415, "Changes need Content-Type: application/json.")
            return None
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            self._error(400, "The body is not valid JSON.")
            return None
        if not isinstance(data, dict):
            self._error(400, "The body must be a JSON object.")
            return None
        return data

    # ---- routes

    def _api(self) -> bool:
        """Pass a /v1 request on to Strata. True when it was one."""
        if self.api_port is None or not proxy.is_api_path(urlsplit(self.path).path):
            return False
        if self.app.on_demand is None:
            proxy.forward(self, self.api_port)
        else:
            self._api_on_demand(urlsplit(self.path).path.rstrip("/"))
        return True

    # ---- on-demand loading (ON_DEMAND=1; strata/scheduler.py, web/models_api.py)

    def _api_error(self, status: int, message: str, kind: str, code: str | None = None) -> None:
        error: dict = {"message": message, "type": kind}
        if code:
            error["code"] = code
        self._send_json(status, {"error": error})

    def _scheduler_error(self, exc: scheduler.OnDemandError) -> None:
        if isinstance(exc, scheduler.Cancelled):
            self.close_connection = True
            return
        kind = {401: "authentication_error", 404: "invalid_request_error"}.get(
            exc.status, "service_unavailable" if exc.status == 503 else "server_error")
        self._api_error(exc.status, supervisor_error(str(exc), key=f"api-{exc.code}"), kind, exc.code)

    def _key_ok(self) -> bool:
        if models_api.authorized(self.headers, self.app.report.api_key):
            return True
        self._api_error(401, "missing or wrong API key", "authentication_error")
        return False

    def _client_gone(self) -> bool:
        """True when the client closed its side while a request waits. The body is read already, so nothing else is
        due on the connection: readable means the peer closed (or sent the next pipelined request)."""
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True

    def _api_on_demand(self, route: str) -> None:
        app = self.app
        if self.command in ("GET", "HEAD") and route == "/v1/models":
            if self._key_ok():
                self._send_json(200, models_api.listing(app))
            return
        if self.command in ("GET", "HEAD") and route.startswith("/v1/models/"):
            if self._key_ok():
                try:
                    self._send_json(200, models_api.retrieve(app, unquote(route[len("/v1/models/"):])))
                except scheduler.OnDemandError as exc:
                    self._scheduler_error(exc)
            return
        if self.command == "POST" and route in INFERENCE_PATHS:
            self._inference()
            return
        proxy.forward(self, self.api_port)

    def _inference(self) -> None:
        """A request that names a model: load it if needed, wait for it, hold it while the answer is passed on."""
        app = self.app
        body = proxy.read_body(self)
        if body is None:
            return
        if not self._key_ok():
            return
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("model"), str):
            proxy.forward_body(self, self.api_port, body)  # no model named: Strata answers as it does directly
            return
        try:
            target = models_api.resolve(app, data["model"])
            keep = scheduler.parse_duration(data["keep_alive"]) if "keep_alive" in data else None
        except scheduler.OnDemandError as exc:
            self._scheduler_error(exc)
            return
        except ValueError as exc:
            self._api_error(400, supervisor_error(str(exc)), "invalid_request_error")
            return
        changed = "keep_alive" in data  # Ollama's per-request keep_alive: not for Strata, so it is dropped
        data.pop("keep_alive", None)
        try:
            lease = app.on_demand.acquire(target.name, keep, cancelled=self._client_gone)
        except scheduler.OnDemandError as exc:
            self._scheduler_error(exc)
            return
        answered = False
        try:
            if not target.passthrough:
                served = models_api.served_id(app, target.name)
                if served and served != data["model"]:
                    data["model"] = served  # Strata's own id: it accepts that one whatever its name rules say
                    changed = True
            answered = proxy.forward_body(self, self.api_port, json.dumps(data).encode() if changed else body)
        finally:
            app.on_demand.release(lease)
        if not answered:
            app.on_demand.mark_unreachable(target.name)

    def _router(self, path: str) -> bool:
        """llama.cpp's router routes on the web UI port, for OpenWebUI's llama.cpp connection type. Key checked, not
        the browser's Host and Origin (API clients send neither). True when it was one of them."""
        route = path.rstrip("/") or "/"
        if self.app.on_demand is None or route not in ("/models", "/models/load", "/models/unload"):
            return False
        app = self.app
        if route == "/models" and self.command in ("GET", "HEAD"):
            if self._key_ok():
                self._send_json(200, models_api.listing(app))
            return True
        if route == "/models" and self.command in ("POST", "DELETE"):
            self.close_connection = True
            self._api_error(501, "Downloads are managed in the Strata Supervisor web UI, not through this API.",
                            "server_error")
            return True
        if self.command != "POST":
            self._error(405, "Method not allowed.")
            return True
        body = self._read_json()
        if body is None or not self._key_ok():
            return True
        name = body.get("model")
        if not isinstance(name, str) or not name:
            self._api_error(400, supervisor_error("The body needs \"model\": the name of a configured model."),
                            "invalid_request_error")
            return True
        wait = parse_qs(urlsplit(self.path).query).get("wait") == ["1"]
        try:
            configured = models_api.resolve_config(app, name)
            if route == "/models/load":
                models_api.check_loadable(app, configured)
                app.on_demand.preload(configured, wait=wait, cancelled=self._client_gone)
            else:
                if app.on_demand.request_unload(configured) and wait:
                    deadline = time.monotonic() + UNLOAD_WAIT_S
                    while app.on_demand.model_status(configured)["value"] != "unloaded":
                        if time.monotonic() > deadline:
                            raise scheduler.LoadTimeout(f"{configured} did not unload in time.")
                        time.sleep(0.5)
            self._send_json(200, {"success": True})
        except scheduler.OnDemandError as exc:
            self._scheduler_error(exc)
        return True

    def do_GET(self) -> None:  # noqa: N802
        if self._api():
            return
        path = urlsplit(self.path).path
        if self._router(path):
            return
        if path == "/api/health":  # the container health check calls 127.0.0.1, whatever ALLOWED_HOSTS says
            self._send_json(200, {"ok": True})
            return
        if not self._host_allowed():
            self._error(403, "This host name is not allowed (ALLOWED_HOSTS).")
            return
        try:
            if path in ("/", "/index.html"):
                page = (FRONTEND / "index.html").read_bytes()
                if self.app.test_system:
                    page = page.replace(b"<body>", b'<body class="test-system">')   # style.css shows the TEST on the logo
                self._send(200, page, "text/html; charset=utf-8")
            elif JS_ROUTE.fullmatch(path) and (FRONTEND / "js" / path[len("/js/"):]).is_file():
                self._send(200, (FRONTEND / "js" / path[len("/js/"):]).read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/style.css":
                self._send(200, (FRONTEND / "style.css").read_bytes(), "text/css; charset=utf-8")
            elif path == "/logo.svg":
                logo = "logo-test.svg" if self.app.test_system else "logo.svg"
                self._send(200, (FRONTEND / logo).read_bytes(), "image/svg+xml")
            elif path == "/api/status":
                self._send_json(200, self.app.status())
            elif path == "/api/models":
                fresh = parse_qs(urlsplit(self.path).query).get("fresh") == ["1"]
                self._send_json(200, self.app.models(fresh=fresh))
            elif path == "/api/model-files":
                self._send_json(200, self.app.model_files())
            elif path == "/api/own-models":
                self._send_json(200, self.app.own_models())
            elif path == "/api/changelog":
                self._send_json(200, self.app.changelog())
            elif path == "/api/hardware":
                self._send_json(200, self.app.hardware())
            elif path == "/api/dashboard-groups":
                self._send_json(200, self.app.dashboard_groups())
            elif path == "/api/settings":
                self._send_json(200, self.app.settings_page())
            elif SETTINGS_TOML_ROUTE.fullmatch(path):
                self._send_json(200, self.app.settings_toml(SETTINGS_TOML_ROUTE.fullmatch(path).group(1)))
            elif path.endswith("/toml") and NAME_ROUTE.fullmatch(path):
                self._send_json(200, self.app.config_toml(NAME_ROUTE.fullmatch(path).group(1)))
            elif path == "/api/live":
                self._send_json(200, self.app.live())
            elif path == "/api/logs":
                self._send_json(200, self.app.logs())
            elif LOG_ROUTE.fullmatch(path):
                name = LOG_ROUTE.fullmatch(path).group(1)
                try:
                    check_model_name(name)
                except LaunchError as exc:
                    self._error(400, str(exc))
                    return
                result = self.app.model_logs(name)
                if result is None:
                    self._error(404, f"Nothing is known about {name}.")
                    return
                self._send_json(200, result)
            else:
                self._error(404, "Not found.")
        except mc.ConfigError as exc:
            self._error(400, str(exc))
        except OSError as exc:
            self._error(500, f"Could not read a file: {exc}")

    do_HEAD = do_GET

    def do_OTHER(self) -> None:  # noqa: N802 - PUT, DELETE, PATCH, OPTIONS: only Strata's API takes them
        if self._api():
            return
        if self._router(urlsplit(self.path).path):
            return
        self.close_connection = True  # the body, if any, is not read
        self._error(405, "Method not allowed.")

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_OTHER

    def do_POST(self) -> None:  # noqa: N802
        if self._api():
            return
        if self._router(urlsplit(self.path).path):
            return
        if not self._host_allowed():
            self._error(403, "This host name is not allowed (ALLOWED_HOSTS).")
            return
        if not self._origin_ok():
            self.close_connection = True
            self._error(403, "Changes are only accepted from this page (Origin does not match Host).")
            return
        body = self._read_json()
        if body is None:
            return
        path = urlsplit(self.path).path
        app = self.app
        try:
            if path == "/api/unload":
                self._send_json(202, app.unload())
                return
            if path == "/api/key":
                self._send_json(200, app.api_key())
                return
            if path == "/api/changelog/seen":
                self._send_json(200, app.changelog_seen())
                return
            if path == "/api/own-models/identify":
                self._send_json(200, app.identify_own_model(body))
                return
            if path == "/api/model-files/update":
                self._send_json(200, app.update_model_file(body))
                return
            if path == "/api/model-files/delete":
                self._send_json(200, app.delete_model_file(body))
                return
            match = DOWNLOAD_ROUTE.fullmatch(path)
            if match:
                action = match.group(1)
                self._send_json(200, app.add_download(body) if action == "add" else app.change_downloads(action, body))
                return
            if path == "/api/dashboard-groups":
                self._send_json(200, app.save_dashboard_groups(body))
                return
            if path == "/api/settings":
                self._send_json(200, app.save_settings(body))
                return
            match = SETTINGS_TOML_ROUTE.fullmatch(path)
            if match:
                self._send_json(200, app.save_settings_toml(match.group(1), body))
                return
            match = NAME_ROUTE.fullmatch(path)
            if not match:
                self._error(404, "Not found.")
                return
            name, action = match.group(1), match.group(2)
            try:
                check_model_name(name)
            except LaunchError as exc:
                raise mc.ConfigError(str(exc)) from None
            if action is None:
                self._send_json(200, app.save(name, body))
            elif action == "delete":
                self._send_json(200, app.delete(name))
            elif action == "rename":
                self._send_json(200, app.rename(name, body))
            elif action == "plan":
                self._send_json(200, app.plan(name, body.get("config")))
            elif action == "toml":
                self._send_json(200, app.save_config_toml(name, body))
            elif action == "load":
                self._send_json(202, app.load(name))
        except (mc.ConfigError, LaunchError) as exc:
            self._error(400 if isinstance(exc, mc.ConfigError) else 409, str(exc))
        except OSError as exc:
            self._error(500, f"File error: {exc}")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address) -> None:
        """A client that closes its connection (often mid-stream under /v1) is normal, not a traceback."""
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


def make_server(app: AppState, port: int, host: str = "", api_port: int | None = None) -> ThreadingHTTPServer:
    """`api_port`: Strata's port, for the API under /v1 on this port; None leaves /v1 out (404)."""
    handler = type("Handler", (_Handler,), {"app": app, "api_port": api_port})
    return _Server((host, port), handler)


def parse_allowed_hosts(raw: str) -> frozenset[str]:
    return frozenset(h.strip().lower() for h in raw.split(",") if h.strip())
