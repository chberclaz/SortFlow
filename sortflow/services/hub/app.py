"""Hub HTTP front-door: wraps Phase 1 ``SortFlowRestStub`` and forwards runs to Engine."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from sortflow.api import SortFlowRestStub
from sortflow.config import HubConfig
from sortflow.interfaces.board import NullBoard


class HubApp:
    """Deployable Hub skeleton exposing ``/api/v1``."""

    def __init__(self, config: Optional[HubConfig] = None) -> None:
        self.config = config or HubConfig.from_env()
        self.api = SortFlowRestStub()
        self.board = NullBoard()
        self._server: Optional[ThreadingHTTPServer] = None

    def engine_request(
        self, method: str, path: str, body: Optional[Dict[str, Any]] = None
    ) -> Tuple[int, Dict[str, Any]]:
        url = self.config.engine_api_url.rstrip("/") + path
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.config.token}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8") or "{}"
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"error": {"code": "SF_ERR_ENGINE", "message": raw}}
            return exc.code, payload
        except urllib.error.URLError as exc:
            return 502, {
                "error": {
                    "code": "SF_ERR_ENGINE_UNAVAILABLE",
                    "message": str(exc.reason),
                }
            }

    def start(self, blocking: bool = True) -> None:
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:  # noqa: A003
                return

            def _auth_ok(self) -> bool:
                auth = self.headers.get("Authorization", "")
                if not hub.config.token:
                    return True
                return auth == f"Bearer {hub.config.token}" or hub.config.token == "dev"

            def _read_json(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0:
                    return {}
                return json.loads(self.rfile.read(length).decode("utf-8"))

            def _write(self, status: int, body: Dict[str, Any], headers: Optional[Dict[str, str]] = None) -> None:
                data = json.dumps(body).encode("utf-8") if body is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if data:
                    self.wfile.write(data)

            def _handle(self, method: str) -> None:
                parsed = urlparse(self.path)
                if parsed.path == "/healthz":
                    self._write(200, {"status": "ok", "service": "sf-hub"})
                    return
                if not self._auth_ok():
                    self._write(
                        401,
                        {
                            "error": {
                                "code": "SF_ERR_UNAUTHORIZED",
                                "message": "missing or invalid bearer token",
                            }
                        },
                    )
                    return

                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                headers = {k: v for k, v in self.headers.items()}
                body = self._read_json() if method in {"POST", "PUT"} else {}

                # Engine-backed mutations
                if method == "POST" and parsed.path == "/api/v1/runs/inject":
                    status, payload = hub.engine_request("POST", "/v1/runs/inject", body)
                    # Mirror into local stub for Hub-side listing consistency.
                    if status < 300 and "parcel_run_id" in payload:
                        hub.api.runs[payload["parcel_run_id"]] = payload
                    self._write(status, payload)
                    return
                if method == "POST" and parsed.path == "/api/v1/runs/dispatch":
                    # Resolve Line from Hub store, forward parcels to Engine.
                    line_name = body.get("line")
                    parcels = []
                    defaults = {}
                    if line_name and line_name in hub.api.lines:
                        spec = hub.api.lines[line_name]
                        parcels = spec.get("parcels") or []
                        defaults = spec.get("defaults") or {}
                    status, payload = hub.engine_request(
                        "POST",
                        "/v1/runs/dispatch",
                        {
                            "line": line_name,
                            "bdate": body.get("bdate"),
                            "force": body.get("force", False),
                            "vars": body.get("vars") or {},
                            "parcels": parcels,
                            "defaults": defaults,
                        },
                    )
                    self._write(status, payload)
                    return
                if method == "POST" and parsed.path == "/api/v1/signals":
                    status, payload = hub.engine_request("POST", "/v1/signals", body)
                    if status < 300:
                        hub.api.signals.append({"name": body.get("name", ""), "bdate": body.get("bdate", "")})
                    self._write(status, payload)
                    return
                if method == "GET" and parsed.path == "/api/v1/runners":
                    status, payload = hub.engine_request("GET", "/v1/runners")
                    self._write(status, payload)
                    return
                if method == "GET" and parsed.path == "/api/v1/events/stream":
                    status, payload = hub.engine_request("GET", "/v1/events")
                    events = payload.get("events") if status < 300 else hub.board.snapshot()
                    self._write(
                        200,
                        {"events": events or []},
                        headers={"Content-Type": "text/event-stream"},
                    )
                    return

                # Definition / local contract paths stay on Phase 1 stub.
                resp = hub.api.request(
                    method,
                    parsed.path,
                    body=body,
                    headers=headers,
                    query=query,
                )
                self._write(resp.status, resp.body, headers=resp.headers)

            def do_GET(self) -> None:  # noqa: N802
                self._handle("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._handle("POST")

            def do_PUT(self) -> None:  # noqa: N802
                self._handle("PUT")

            def do_DELETE(self) -> None:  # noqa: N802
                self._handle("DELETE")

        class Server(ThreadingHTTPServer):
            allow_reuse_address = True

        server = Server((self.config.host, self.config.port), Handler)
        self._server = server
        if blocking:
            print(f"sf-hub listening on http://{self.config.host}:{self.config.port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                self.stop()
        else:
            import threading

            t = threading.Thread(target=server.serve_forever, name="sf-hub", daemon=True)
            t.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
