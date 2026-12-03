"""Hub HTTP front-door: /api/v1, Board SSE console, Vault, GitOps."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from sortflow.api import SortFlowRestStub
from sortflow.board.sse import EventBus, format_sse
from sortflow.config import HubConfig
from sortflow.gitops.sync import GitOpsSync
from sortflow.vault.store import FileVault, MemoryVault, load_vault_from_env


def _board_html() -> bytes:
    # Prefer package resource; fall back to source tree path.
    try:
        return resources.files("sortflow.board").joinpath("static/index.html").read_bytes()
    except Exception:  # noqa: BLE001
        path = Path(__file__).resolve().parents[2] / "board" / "static" / "index.html"
        return path.read_bytes()


class HubApp:
    """Deployable Hub exposing ``/api/v1`` + Board UI."""

    def __init__(
        self,
        config: Optional[HubConfig] = None,
        vault: Optional[MemoryVault] = None,
        event_bus: Optional[EventBus] = None,
    ) -> None:
        self.config = config or HubConfig.from_env()
        self.api = SortFlowRestStub()
        self.events = event_bus or EventBus()
        if vault is not None:
            self.vault = vault
        elif self.config.vault_file:
            self.vault = FileVault(self.config.vault_file)
        else:
            self.vault = load_vault_from_env()
        self.gitops = GitOpsSync(
            hub_url=f"http://{self.config.host}:{self.config.port}",
            token=self.config.token,
            root=self.config.gitops_root or ".",
        )
        self._server: Optional[ThreadingHTTPServer] = None
        self._stop = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None

    def engine_request(
        self, method: str, path: str, body: Optional[Dict[str, Any]] = None
    ) -> Tuple[int, Dict[str, Any]]:
        url = self.config.engine_api_url.rstrip("/") + path
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.token}",
            },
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

    def _start_event_poller(self) -> None:
        hub = self

        def loop() -> None:
            after = 0
            while not hub._stop.is_set():
                status, payload = hub.engine_request("GET", f"/v1/events?after_id={after}")
                if status < 300:
                    for ev in payload.get("events") or []:
                        after = max(after, int(ev.get("id") or 0))
                        hub.events.publish({k: v for k, v in ev.items() if k != "id"})
                hub._stop.wait(0.75)

        self._poll_thread = threading.Thread(target=loop, name="sf-hub-events", daemon=True)
        self._poll_thread.start()

    def start(self, blocking: bool = True) -> None:
        hub = self
        self._start_event_poller()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args) -> None:  # noqa: A003
                return

            def _auth_ok(self) -> bool:
                auth = self.headers.get("Authorization", "")
                qs = parse_qs(urlparse(self.path).query)
                token_q = (qs.get("token") or [None])[0]
                if not hub.config.token:
                    return True
                if token_q == hub.config.token:
                    return True
                return auth == f"Bearer {hub.config.token}" or hub.config.token == "dev"

            def _read_json(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0:
                    return {}
                return json.loads(self.rfile.read(length).decode("utf-8"))

            def _write(
                self,
                status: int,
                body: Any,
                headers: Optional[Dict[str, str]] = None,
                raw: Optional[bytes] = None,
            ) -> None:
                if raw is not None:
                    data = raw
                elif body is None:
                    data = b""
                else:
                    data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                ctype = (headers or {}).get("Content-Type", "application/json")
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                for k, v in (headers or {}).items():
                    if k.lower() == "content-type":
                        continue
                    self.send_header(k, v)
                self.end_headers()
                if data:
                    self.wfile.write(data)

            def _stream_sse(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                after = 0
                try:
                    # Replay recent buffer first.
                    for ev in hub.events.snapshot(0):
                        after = int(ev.get("id") or after)
                        self.wfile.write(format_sse(ev))
                        self.wfile.flush()
                    while not hub._stop.is_set():
                        batch = hub.events.snapshot(after)
                        if batch:
                            for ev in batch:
                                after = int(ev.get("id") or after)
                                if ev.get("type") == "heartbeat":
                                    continue
                                self.wfile.write(format_sse(ev))
                                self.wfile.flush()
                        else:
                            # Comment keepalive
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            time.sleep(1.0)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

            def _handle(self, method: str) -> None:
                parsed = urlparse(self.path)
                path = parsed.path

                if path in {"/", "/board", "/board/"}:
                    self._write(
                        200,
                        None,
                        headers={"Content-Type": "text/html; charset=utf-8"},
                        raw=_board_html(),
                    )
                    return
                if path == "/healthz":
                    self._write(200, {"status": "ok", "service": "sf-hub"})
                    return
                if method == "OPTIONS":
                    self.send_response(204)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Idempotency-Key")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
                    self.end_headers()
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

                if method == "GET" and path == "/api/v1/events/stream":
                    self._stream_sse()
                    return

                # Board convenience APIs (proxy Engine)
                if method == "GET" and path == "/api/v1/board/runs":
                    status, payload = hub.engine_request("GET", "/v1/runs")
                    self._write(status, payload)
                    return
                if method == "GET" and path == "/api/v1/board/signals":
                    status, payload = hub.engine_request("GET", "/v1/signals")
                    # Normalize engine shape into items with optional bdate.
                    items = payload.get("items") if status < 300 else []
                    self._write(200, {"items": items or []})
                    return

                # Vault admin (names only on list — never return secret values)
                if method == "GET" and path == "/api/v1/vault/secrets":
                    self._write(200, {"items": [{"name": n} for n in hub.vault.list_names()]})
                    return
                if method == "PUT" and path.startswith("/api/v1/vault/secrets/"):
                    name = path.rsplit("/", 1)[-1]
                    hub.vault.put(name, str(body.get("value", "")))
                    hub.events.publish({"type": "vault.upserted", "name": name})
                    self._write(200, {"name": name, "stored": True})
                    return
                if method == "DELETE" and path.startswith("/api/v1/vault/secrets/"):
                    name = path.rsplit("/", 1)[-1]
                    hub.vault.delete(name)
                    self._write(204, {})
                    return

                # GitOps sync
                if method == "POST" and path == "/api/v1/gitops/sync":
                    root = body.get("root") or hub.config.gitops_root or "."
                    syncer = GitOpsSync(
                        hub_url=f"http://127.0.0.1:{hub.config.port}",
                        token=hub.config.token,
                        root=root,
                    )
                    # Deploy via in-process API stub to avoid nested HTTP deadlock.
                    results = []
                    for file_path in syncer.discover():
                        try:
                            raw = file_path.read_text(encoding="utf-8")
                        except OSError as exc:
                            results.append({"path": str(file_path), "status": "error", "error": str(exc)})
                            continue
                        resp = hub.api.request(
                            "POST",
                            "/api/v1/lines",
                            body={"format": "yaml", "content": raw},
                            headers={"Authorization": f"Bearer {hub.config.token}"},
                        )
                        if resp.status < 300:
                            hub.events.publish(
                                {
                                    "type": "gitops.deployed",
                                    "line": resp.body.get("line"),
                                    "version": resp.body.get("version"),
                                    "path": str(file_path),
                                }
                            )
                            results.append(
                                {
                                    "path": str(file_path),
                                    "status": "deployed",
                                    "line": resp.body.get("line"),
                                    "version": resp.body.get("version"),
                                }
                            )
                        else:
                            err = (resp.body.get("error") or {}).get("message")
                            results.append(
                                {"path": str(file_path), "status": "rejected", "error": err}
                            )
                    self._write(200, {"results": results})
                    return

                # Operator actions → Engine  (/api/v1/runs/{id}/actions/{action})
                if method == "POST" and path.startswith("/api/v1/runs/") and "/actions/" in path:
                    parts = path.strip("/").split("/")
                    if len(parts) >= 6 and parts[2] == "runs" and parts[4] == "actions":
                        run_id, action = parts[3], parts[5]
                        status, payload = hub.engine_request(
                            "POST",
                            f"/v1/runs/{run_id}/actions",
                            {"action": action, **body},
                        )
                        if status < 300:
                            hub.events.publish(
                                {
                                    "type": "parcel.state_changed",
                                    "parcel_run_id": run_id,
                                    "state": payload.get("state"),
                                    "action": action,
                                }
                            )
                        self._write(status, payload)
                        return

                if method == "POST" and path == "/api/v1/runs/inject":
                    # Inject secrets into env_vars before Engine sees them.
                    env = dict(body.get("env_vars") or {})
                    if env:
                        try:
                            body = {**body, "env_vars": hub.vault.inject_env(env)}
                        except KeyError as exc:
                            self._write(
                                400,
                                {
                                    "error": {
                                        "code": "SF_ERR_SECRET_MISSING",
                                        "message": str(exc),
                                    }
                                },
                            )
                            return
                    status, payload = hub.engine_request("POST", "/v1/runs/inject", body)
                    if status < 300 and "parcel_run_id" in payload:
                        hub.api.runs[payload["parcel_run_id"]] = payload
                        hub.events.publish(
                            {
                                "type": "parcel.state_changed",
                                "parcel_run_id": payload["parcel_run_id"],
                                "state": payload.get("state"),
                            }
                        )
                    self._write(status, payload)
                    return
                if method == "POST" and path == "/api/v1/runs/dispatch":
                    line_name = body.get("line")
                    parcels = []
                    defaults = {}
                    if line_name and line_name in hub.api.lines:
                        spec = hub.api.lines[line_name]
                        parcels = spec.get("parcels") or []
                        defaults = spec.get("defaults") or {}
                        # Resolve secrets in parcel env at dispatch time.
                        resolved = []
                        for p in parcels:
                            p = dict(p)
                            if p.get("env"):
                                try:
                                    p["env"] = hub.vault.inject_env(
                                        {str(k): str(v) for k, v in p["env"].items()}
                                    )
                                except KeyError as exc:
                                    self._write(
                                        400,
                                        {
                                            "error": {
                                                "code": "SF_ERR_SECRET_MISSING",
                                                "message": str(exc),
                                            }
                                        },
                                    )
                                    return
                            resolved.append(p)
                        parcels = resolved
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
                if method == "POST" and path == "/api/v1/signals":
                    status, payload = hub.engine_request("POST", "/v1/signals", body)
                    if status < 300:
                        hub.api.signals.append(
                            {"name": body.get("name", ""), "bdate": body.get("bdate", "")}
                        )
                        hub.events.publish(
                            {"type": "signal.emitted", "name": body.get("name"), "bdate": body.get("bdate")}
                        )
                    self._write(status, payload)
                    return
                if method == "GET" and path == "/api/v1/runners":
                    status, payload = hub.engine_request("GET", "/v1/runners")
                    self._write(status, payload)
                    return
                if method == "GET" and path == "/api/v1/gates":
                    from sortflow.gates import default_registry

                    self._write(200, {"items": [{"name": n} for n in default_registry().names()]})
                    return

                # Definition / local contract paths stay on Phase 1 stub.
                resp = hub.api.request(
                    method,
                    path,
                    body=body,
                    headers=headers,
                    query=query,
                )
                if method == "POST" and path == "/api/v1/lines" and resp.status < 300:
                    hub.events.publish(
                        {
                            "type": "gitops.deployed",
                            "line": resp.body.get("line"),
                            "version": resp.body.get("version"),
                            "source": "api",
                        }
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

            def do_OPTIONS(self) -> None:  # noqa: N802
                self._handle("OPTIONS")

        class Server(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        server = Server((self.config.host, self.config.port), Handler)
        self._server = server
        if blocking:
            print(
                f"sf-hub listening on http://{self.config.host}:{self.config.port} "
                f"(Board UI at /board)",
                flush=True,
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                self.stop()
        else:
            t = threading.Thread(target=server.serve_forever, name="sf-hub", daemon=True)
            t.start()

    def stop(self) -> None:
        self._stop.set()
        if self._server is not None:
            self._server.shutdown()
