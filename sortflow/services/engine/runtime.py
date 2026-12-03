"""Engine runtime: MiniEngine + Runner control channel + Hub internal API."""

from __future__ import annotations

import json
import socket
import socketserver
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from sortflow.board.sse import EventBus
from sortflow.config import EngineConfig
from sortflow.engine import ParcelRun, SortFlowMiniEngine
from sortflow.services.protocol import decode_messages, send_msg
from sortflow.vault.store import FileVault, MemoryVault, load_vault_from_env


class _BoardAdapter:
    """Adapt EventBus to the Phase 2 ``publish_event`` / ``snapshot`` surface."""

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus

    def publish_event(self, event: Dict[str, Any]) -> None:
        self.bus.publish(event)

    def snapshot(self) -> list:
        return self.bus.snapshot()


class _RunnerSession:
    def __init__(self, runner_id: str, conn: socket.socket, addr: Tuple[str, int]) -> None:
        self.runner_id = runner_id
        self.conn = conn
        self.addr = addr
        self.lock = threading.Lock()
        self.last_heartbeat = time.time()
        self.cpu_load = 0.0
        self.online = True

    def send(self, payload: Dict[str, Any]) -> None:
        with self.lock:
            send_msg(self.conn, payload)


class EngineRuntime:
    """In-process Engine that can be started as ``sf-engine``."""

    def __init__(
        self,
        config: Optional[EngineConfig] = None,
        vault: Optional[MemoryVault] = None,
        event_bus: Optional[EventBus] = None,
    ) -> None:
        self.config = config or EngineConfig.from_env()
        self.mini = SortFlowMiniEngine()
        self.events = event_bus or EventBus()
        self.board = _BoardAdapter(self.events)
        if vault is not None:
            self.vault = vault
        elif self.config.vault_file:
            self.vault = FileVault(self.config.vault_file)
        else:
            self.vault = load_vault_from_env()
        self.runners: Dict[str, _RunnerSession] = {}
        self._runners_lock = threading.Lock()
        self._pending_dispatch: Dict[str, str] = {}  # parcel_run_id -> runner_id
        self._parcel_meta: Dict[str, Dict[str, Any]] = {}
        self._stop = threading.Event()
        self._runner_server: Optional[socketserver.ThreadingTCPServer] = None
        self._api_server: Optional[ThreadingHTTPServer] = None
        self._threads: List[threading.Thread] = []

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self, blocking: bool = True) -> None:
        self._start_runner_listener()
        self._start_api_server()
        tick = threading.Thread(target=self._tick_loop, name="sf-engine-tick", daemon=True)
        tick.start()
        self._threads.append(tick)
        if blocking:
            try:
                while not self._stop.is_set():
                    time.sleep(0.2)
            except KeyboardInterrupt:
                self.stop()

    def stop(self) -> None:
        self._stop.set()
        if self._runner_server is not None:
            self._runner_server.shutdown()
        if self._api_server is not None:
            self._api_server.shutdown()

    def _start_runner_listener(self) -> None:
        runtime = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:  # noqa: N802
                runtime._handle_runner_conn(self.request, self.client_address)

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        server = Server((self.config.host, self.config.runner_port), Handler)
        self._runner_server = server
        t = threading.Thread(target=server.serve_forever, name="sf-engine-runner-tcp", daemon=True)
        t.start()
        self._threads.append(t)

    def _start_api_server(self) -> None:
        runtime = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:  # noqa: A003
                return

            def _read_json(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0:
                    return {}
                return json.loads(self.rfile.read(length).decode("utf-8"))

            def _write(self, status: int, body: Dict[str, Any]) -> None:
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path == "/healthz":
                    self._write(200, {"status": "ok", "service": "sf-engine"})
                    return
                if parsed.path == "/v1/runners":
                    with runtime._runners_lock:
                        items = [
                            {
                                "id": s.runner_id,
                                "status": "ONLINE" if s.online else "OFFLINE",
                                "cpu_load": s.cpu_load,
                                "last_heartbeat": s.last_heartbeat,
                            }
                            for s in runtime.runners.values()
                        ]
                    self._write(200, {"items": items})
                    return
                if parsed.path == "/v1/runs":
                    items = [
                        {
                            "parcel_run_id": r.run_id,
                            "parcel_id": r.parcel_id,
                            "state": r.state,
                            "attempts": r.attempts,
                        }
                        for r in runtime.mini.runs.values()
                    ]
                    self._write(200, {"items": items})
                    return
                if parsed.path == "/v1/signals":
                    self._write(
                        200,
                        {"items": [{"name": s} for s in sorted(runtime.mini.signals)]},
                    )
                    return
                if parsed.path == "/v1/events":
                    qs = parse_qs(parsed.query)
                    after = int((qs.get("after_id") or ["0"])[0])
                    self._write(200, {"events": runtime.events.snapshot(after_id=after)})
                    return
                self._write(404, {"error": {"code": "SF_ERR_NOT_FOUND", "message": parsed.path}})

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                body = self._read_json()
                if parsed.path == "/v1/runs/inject":
                    run_id = body.get("parcel_run_id") or f"pr_{uuid.uuid4().hex[:8]}"
                    run = ParcelRun(
                        run_id=run_id,
                        parcel_id=body.get("name") or body.get("parcel_id") or run_id,
                        wait_signals=list(body.get("wait_for_signals") or []),
                        emit_signals=list(body.get("emit_signals") or []),
                        locks=[
                            lk if isinstance(lk, str) else lk["name"]
                            for lk in (body.get("locks") or [])
                        ],
                        max_attempts=int(body.get("max_attempts") or 1),
                        route_on_fail=body.get("route_on_fail") or "quarantine",
                    )
                    runtime._parcel_meta[run_id] = {
                        "command": body.get("command") or body.get("cmd") or "/bin/true",
                        "runner": body.get("runner"),
                        "run_as": body.get("run_as") or "",
                        "env_vars": body.get("env_vars") or {},
                        "task_type": body.get("task_type") or "shell",
                        "timeout_seconds": int(body.get("timeout_seconds") or 0),
                        # Gate plugin payloads (mft/k8s/sap/http/db)
                        "mft": body.get("mft"),
                        "k8s": body.get("k8s"),
                        "sap": body.get("sap"),
                        "http": body.get("http"),
                        "db": body.get("db"),
                    }
                    runtime.mini.submit(run)
                    runtime.board.publish_event(
                        {"type": "parcel.state_changed", "parcel_run_id": run_id, "state": run.state}
                    )
                    self._write(201, {"parcel_run_id": run_id, "state": run.state})
                    return
                if parsed.path == "/v1/runs/dispatch":
                    parcels = body.get("parcels") or []
                    created = []
                    defaults = body.get("defaults") or {}
                    for p in parcels:
                        run_id = f"pr_{uuid.uuid4().hex[:8]}"
                        run = ParcelRun(
                            run_id=run_id,
                            parcel_id=p["id"],
                            wait_signals=list(p.get("wait_for_signals") or []),
                            emit_signals=list(
                                (p.get("on_success") or {}).get("emit_signals") or []
                            ),
                            locks=[lk["name"] for lk in (p.get("locks") or [])],
                            max_attempts=int(
                                (defaults.get("retries") or {}).get("max_attempts", 1)
                            ),
                        )
                        runtime._parcel_meta[run_id] = {
                            "command": p.get("command") or "/bin/true",
                            "runner": p.get("runner"),
                            "run_as": defaults.get("run_as") or "",
                            "env_vars": p.get("env") or {},
                            "task_type": p.get("type") or "shell",
                            "timeout_seconds": int(p.get("timeout_seconds") or 0),
                            "mft": p.get("mft"),
                            "k8s": p.get("k8s"),
                            "sap": p.get("sap"),
                            "http": p.get("http"),
                            "db": p.get("db"),
                        }
                        runtime.mini.submit(run)
                        created.append(run_id)
                    batch_id = f"br_{uuid.uuid4().hex[:6]}"
                    self._write(
                        202,
                        {
                            "batch_run_id": batch_id,
                            "parcels_created": len(created),
                            "runs": created,
                        },
                    )
                    return
                if parsed.path == "/v1/signals":
                    name = body["name"]
                    runtime.mini.add_signal(name)
                    runtime.board.publish_event({"type": "signal.emitted", "name": name})
                    self._write(201, {"name": name})
                    return
                if parsed.path.startswith("/v1/runs/") and parsed.path.endswith("/actions"):
                    parts = parsed.path.strip("/").split("/")
                    run_id = parts[2]
                    action = body.get("action")
                    if run_id not in runtime.mini.runs:
                        self._write(
                            404,
                            {"error": {"code": "SF_ERR_NOT_FOUND", "message": run_id}},
                        )
                        return
                    run = runtime.mini.runs[run_id]
                    if action == "bypass":
                        runtime.mini.bypass(run_id)
                    elif action == "rerun":
                        run.state = "WAITING_DEPS"
                        runtime.mini.evaluate()
                    else:
                        self._write(
                            400,
                            {
                                "error": {
                                    "code": "SF_ERR_INVALID_ACTION",
                                    "message": f"unsupported {action}",
                                }
                            },
                        )
                        return
                    self._write(200, {"state": run.state})
                    return
                self._write(404, {"error": {"code": "SF_ERR_NOT_FOUND", "message": parsed.path}})

        class Server(ThreadingHTTPServer):
            allow_reuse_address = True

        server = Server((self.config.host, self.config.api_port), Handler)
        self._api_server = server
        t = threading.Thread(target=server.serve_forever, name="sf-engine-api", daemon=True)
        t.start()
        self._threads.append(t)

    # ------------------------------------------------------------------
    # Runner channel (gRPC contract mirrored as framed JSON)
    # ------------------------------------------------------------------

    def _handle_runner_conn(self, conn: socket.socket, addr: Tuple[str, int]) -> None:
        buf = bytearray()
        session: Optional[_RunnerSession] = None
        try:
            conn.settimeout(60.0)
            while not self._stop.is_set():
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                for msg in decode_messages(buf):
                    session = self._on_runner_message(session, conn, addr, msg) or session
        except (ConnectionError, OSError, TimeoutError):
            pass
        finally:
            if session is not None:
                with self._runners_lock:
                    existing = self.runners.get(session.runner_id)
                    if existing is session:
                        session.online = False
                        del self.runners[session.runner_id]
            try:
                conn.close()
            except OSError:
                pass

    def _on_runner_message(
        self,
        session: Optional[_RunnerSession],
        conn: socket.socket,
        addr: Tuple[str, int],
        msg: Dict[str, Any],
    ) -> Optional[_RunnerSession]:
        kind = msg.get("type")
        if kind == "register":
            runner_id = msg.get("runner_id") or f"runner-{addr[0]}"
            session = _RunnerSession(runner_id, conn, addr)
            with self._runners_lock:
                self.runners[runner_id] = session
            send_msg(conn, {"type": "registered", "runner_id": runner_id})
            self.board.publish_event({"type": "runner.online", "runner_id": runner_id})
            return session

        if session is None:
            return None

        if kind == "heartbeat":
            session.last_heartbeat = time.time()
            session.cpu_load = float(msg.get("cpu_load") or 0.0)
            return session

        if kind == "parcel_started":
            self.board.publish_event(
                {
                    "type": "parcel.state_changed",
                    "parcel_run_id": msg.get("parcel_run_id"),
                    "state": "RUNNING",
                }
            )
            return session

        if kind == "parcel_completed":
            run_id = msg["parcel_run_id"]
            exit_code = int(msg.get("exit_code") or 0)
            if run_id in self.mini.runs:
                self.mini.complete(run_id, exit_code)
                state = self.mini.runs[run_id].state
                self.board.publish_event(
                    {
                        "type": "parcel.state_changed",
                        "parcel_run_id": run_id,
                        "state": state,
                    }
                )
                if state == "QUARANTINED":
                    self.board.publish_event(
                        {
                            "type": "quarantine.entered",
                            "parcel_run_id": run_id,
                        }
                    )
            self._pending_dispatch.pop(run_id, None)
            return session

        return session

    # ------------------------------------------------------------------
    # Scheduling tick
    # ------------------------------------------------------------------

    def _tick_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._dispatch_ready()
            except Exception:  # noqa: BLE001 — keep tick alive
                pass
            self._stop.wait(self.config.tick_seconds)

    def _dispatch_ready(self) -> None:
        for run in list(self.mini.runs.values()):
            if run.state != "RUNNING":
                continue
            if run.run_id in self._pending_dispatch:
                continue
            meta = self._parcel_meta.get(run.run_id) or {}
            preferred = meta.get("runner")
            session = self._pick_runner(preferred)
            if session is None:
                continue
            try:
                env = self.vault.inject_env(dict(meta.get("env_vars") or {}))
            except KeyError as exc:
                self.board.publish_event(
                    {
                        "type": "parcel.state_changed",
                        "parcel_run_id": run.run_id,
                        "state": "WAITING_DEPS",
                        "error": f"vault: {exc}",
                    }
                )
                continue
            dispatch_payload = {
                "parcel_run_id": run.run_id,
                "task_type": meta.get("task_type") or "shell",
                "command": meta.get("command") or "/bin/true",
                "run_as": meta.get("run_as") or "",
                "env_vars": env,
                "timeout_seconds": int(meta.get("timeout_seconds") or 0),
            }
            for gate_key in ("mft", "k8s", "sap", "http", "db"):
                if meta.get(gate_key):
                    dispatch_payload[gate_key] = meta[gate_key]
            directive = {
                "type": "directive",
                "directive": "dispatch",
                "dispatch": dispatch_payload,
            }
            try:
                session.send(directive)
            except OSError:
                continue
            self._pending_dispatch[run.run_id] = session.runner_id
            self.board.publish_event(
                {
                    "type": "parcel.state_changed",
                    "parcel_run_id": run.run_id,
                    "state": "DISPATCHED",
                    "runner": session.runner_id,
                }
            )

    def _pick_runner(self, preferred: Optional[str]) -> Optional[_RunnerSession]:
        with self._runners_lock:
            if preferred and preferred in self.runners and self.runners[preferred].online:
                return self.runners[preferred]
            for session in self.runners.values():
                if session.online:
                    return session
        return None
