"""Lightweight REST /api/v1 and runner gRPC contract stubs (TS-04).

These stubs are sufficient for contract tests: status codes, Idempotency-Key
deduplication, SF_ERR_* envelopes, and DispatchParcelRequest / ParcelCompleted
roundtrips. They are not a deployable Hub/Engine/Runner.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import json
import uuid

from sortflow.compiler import SortFlowValidationError, validate_line_yaml
from sortflow.errors import (
    SF_ERR_IDEMPOTENCY_CONFLICT,
    SF_ERR_INVALID_ACTION,
    SF_ERR_NOT_FOUND,
    SortFlowError,
    new_request_id,
)


ALLOWED_ACTIONS = frozenset({"hold", "release", "rerun", "bypass", "kill", "route"})


@dataclass
class ApiResponse:
    status: int
    body: Dict[str, Any]
    headers: Dict[str, str] = field(default_factory=dict)


class SortFlowRestStub:
    """In-process REST /api/v1 stub with idempotency and error envelopes."""

    def __init__(self) -> None:
        self.lines: Dict[str, Dict[str, Any]] = {}
        self.line_versions: Dict[str, int] = {}
        self.runs: Dict[str, Dict[str, Any]] = {}
        self.signals: List[Dict[str, str]] = []
        self.vars: Dict[str, Dict[str, str]] = {}  # pool -> {key: value}
        self.locks: Dict[str, Dict[str, Any]] = {}
        self.runners: Dict[str, Dict[str, Any]] = {
            "srv-01": {"id": "srv-01", "status": "ONLINE", "cpu_load": 0.1}
        }
        self.events: List[Dict[str, Any]] = []
        # idempotency_key -> (method, path, response)
        self._idempotency: Dict[str, ApiResponse] = {}
        self._idempotency_payload: Dict[str, str] = {}

    def request(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        query: Optional[Dict[str, str]] = None,
    ) -> ApiResponse:
        headers = headers or {}
        query = query or {}
        body = body or {}
        request_id = headers.get("X-Request-Id", new_request_id())
        idem = headers.get("Idempotency-Key")

        fingerprint = f"{method}:{path}:{json.dumps(body, sort_keys=True, default=str)}"

        if method.upper() == "POST" and idem:
            cached = self._idempotency.get(idem)
            if cached is not None:
                # Same key + same fingerprint → replay; conflict otherwise.
                if self._idempotency_payload.get(idem) != fingerprint:
                    return ApiResponse(
                        status=409,
                        body=SortFlowError(
                            code=SF_ERR_IDEMPOTENCY_CONFLICT,
                            message="Idempotency-Key reused with different payload",
                            request_id=request_id,
                        ).to_dict(),
                    )
                return cached

        try:
            resp = self._dispatch(method.upper(), path, body, query, request_id)
        except SortFlowValidationError as exc:
            resp = ApiResponse(status=400, body=exc.to_envelope(request_id))

        if method.upper() == "POST" and idem and resp.status < 500:
            self._idempotency[idem] = resp
            self._idempotency_payload[idem] = fingerprint
        return resp

    def _dispatch(
        self,
        method: str,
        path: str,
        body: Dict[str, Any],
        query: Dict[str, str],
        request_id: str,
    ) -> ApiResponse:
        # Normalize /api/v1 prefix.
        if path.startswith("/api/v1"):
            path = path[len("/api/v1") :] or "/"

        if method == "POST" and path == "/lines/validate":
            content = body.get("content", "")
            doc = validate_line_yaml(content)
            warnings = doc.get("_sortflow", {}).get("warnings", [])
            return ApiResponse(200, {"valid": True, "warnings": warnings})

        if method == "POST" and path == "/lines":
            content = body.get("content", "")
            doc = validate_line_yaml(content)
            name = doc["metadata"]["name"]
            version = self.line_versions.get(name, 0) + 1
            self.line_versions[name] = version
            self.lines[name] = doc
            return ApiResponse(201, {"line": name, "version": version})

        if method == "GET" and path == "/lines":
            items = [
                {"line": name, "version": self.line_versions.get(name, 1)}
                for name in self.lines
            ]
            return ApiResponse(200, {"items": items})

        if method == "GET" and path.startswith("/lines/"):
            name = path.split("/", 2)[2]
            if name not in self.lines:
                return self._not_found(request_id, f"Line '{name}' not found")
            return ApiResponse(200, {"line": name, "spec": self.lines[name]})

        if method == "DELETE" and path.startswith("/lines/"):
            name = path.split("/", 2)[2]
            self.lines.pop(name, None)
            return ApiResponse(204, {})

        if method == "POST" and path == "/runs/dispatch":
            batch_run_id = f"br_{uuid.uuid4().hex[:6]}"
            line = body.get("line")
            parcels_created = 0
            if line and line in self.lines:
                parcels_created = len(self.lines[line].get("parcels", []))
            return ApiResponse(
                202,
                {
                    "batch_run_id": batch_run_id,
                    "parcels_created": parcels_created,
                    "line": line,
                    "bdate": body.get("bdate"),
                },
            )

        if method == "POST" and path == "/runs/inject":
            run_id = f"pr_{uuid.uuid4().hex[:6]}"
            run = {
                "parcel_run_id": run_id,
                "state": "WAITING_DEPS",
                "name": body.get("name"),
                "runner": body.get("runner"),
                "command": body.get("command"),
            }
            self.runs[run_id] = run
            self.events.append({"type": "parcel.state_changed", "parcel_run_id": run_id, "state": "WAITING_DEPS"})
            return ApiResponse(201, run)

        if method == "GET" and path == "/runs":
            items = list(self.runs.values())
            state = query.get("state")
            if state:
                items = [r for r in items if r.get("state") == state]
            return ApiResponse(200, {"items": items, "next_cursor": None})

        if method == "GET" and path.startswith("/runs/") and path.count("/") == 2:
            run_id = path.split("/")[2]
            if run_id not in self.runs:
                return self._not_found(request_id, f"Run '{run_id}' not found")
            return ApiResponse(200, self.runs[run_id])

        if method == "POST" and "/actions/" in path:
            # /runs/{run_id}/actions/{action}
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[0] != "runs" or parts[2] != "actions":
                return self._not_found(request_id, f"Unknown path {path}")
            run_id, action = parts[1], parts[3]
            if action not in ALLOWED_ACTIONS:
                return ApiResponse(
                    400,
                    SortFlowError(
                        code=SF_ERR_INVALID_ACTION,
                        message=f"Unknown action '{action}'",
                        request_id=request_id,
                    ).to_dict(),
                )
            if run_id not in self.runs:
                return self._not_found(request_id, f"Run '{run_id}' not found")
            state_map = {
                "hold": "HELD",
                "release": "WAITING_DEPS",
                "rerun": "WAITING_DEPS",
                "bypass": "BYPASSED_OK",
                "kill": "FAILED",
                "route": "WAITING_DEPS",
            }
            self.runs[run_id]["state"] = state_map[action]
            self.events.append(
                {"type": "parcel.state_changed", "parcel_run_id": run_id, "state": state_map[action]}
            )
            return ApiResponse(200, {"state": state_map[action]})

        if method == "GET" and path == "/signals":
            return ApiResponse(200, {"items": list(self.signals)})

        if method == "POST" and path == "/signals":
            item = {"name": body["name"], "bdate": body.get("bdate", "")}
            self.signals.append(item)
            self.events.append({"type": "signal.emitted", **item})
            return ApiResponse(201, item)

        if method == "DELETE" and path.startswith("/signals/"):
            name = path.split("/", 2)[2]
            bdate = query.get("bdate", "")
            self.signals = [
                s for s in self.signals if not (s["name"] == name and s.get("bdate", "") == bdate)
            ]
            return ApiResponse(204, {})

        if method == "GET" and path == "/events/stream":
            # Stub returns buffered events (SSE would stream these).
            return ApiResponse(
                200,
                {"events": list(self.events)},
                headers={"Content-Type": "text/event-stream"},
            )

        if method == "GET" and path == "/runners":
            return ApiResponse(200, {"items": list(self.runners.values())})

        if method == "GET" and path == "/locks":
            return ApiResponse(200, {"items": list(self.locks.values())})

        return self._not_found(request_id, f"Unknown path {method} {path}")

    def _not_found(self, request_id: str, message: str) -> ApiResponse:
        return ApiResponse(
            404,
            SortFlowError(code=SF_ERR_NOT_FOUND, message=message, request_id=request_id).to_dict(),
        )


# ---------------------------------------------------------------------------
# gRPC contract stubs (Python dataclasses mirroring the protobuf messages)
# ---------------------------------------------------------------------------


@dataclass
class DispatchParcelRequest:
    parcel_run_id: str
    task_type: str = "shell"
    command: str = ""
    run_as: str = ""
    env_vars: Dict[str, str] = field(default_factory=dict)
    timeout_seconds: int = 0


@dataclass
class ParcelCompleted:
    parcel_run_id: str
    exit_code: int = 0
    status: str = "SUCCEEDED"
    error_message: str = ""
    duration_ms: int = 0


@dataclass
class Heartbeat:
    runner_id: str
    cpu_load: float = 0.0


@dataclass
class EngineDirective:
    dispatch: Optional[DispatchParcelRequest] = None
    kill_parcel_run_id: Optional[str] = None
    ping: bool = False


@dataclass
class RunnerEvent:
    heartbeat: Optional[Heartbeat] = None
    started_parcel_run_id: Optional[str] = None
    completed: Optional[ParcelCompleted] = None


class SortFlowGrpcStub:
    """Bidirectional stream stub for RunnerControlService.Connect roundtrips."""

    def __init__(self) -> None:
        self.engine_outbox: List[EngineDirective] = []
        self.runner_inbox: List[RunnerEvent] = []
        self.completed: Dict[str, ParcelCompleted] = {}

    def engine_send(self, directive: EngineDirective) -> None:
        self.engine_outbox.append(directive)

    def runner_poll(self) -> Optional[EngineDirective]:
        if not self.engine_outbox:
            return None
        return self.engine_outbox.pop(0)

    def runner_send(self, event: RunnerEvent) -> None:
        self.runner_inbox.append(event)
        if event.completed is not None:
            self.completed[event.completed.parcel_run_id] = event.completed

    def roundtrip_dispatch(
        self,
        request: DispatchParcelRequest,
        exit_code: int = 0,
        duration_ms: int = 10,
    ) -> ParcelCompleted:
        """Simulate Engine→Runner dispatch and Runner→Engine completion."""
        self.engine_send(EngineDirective(dispatch=request))
        directive = self.runner_poll()
        assert directive is not None and directive.dispatch is not None
        status = "SUCCEEDED" if exit_code == 0 else "FAILED"
        completed = ParcelCompleted(
            parcel_run_id=directive.dispatch.parcel_run_id,
            exit_code=exit_code,
            status=status,
            duration_ms=duration_ms,
        )
        self.runner_send(
            RunnerEvent(started_parcel_run_id=request.parcel_run_id)
        )
        self.runner_send(RunnerEvent(completed=completed))
        return completed
