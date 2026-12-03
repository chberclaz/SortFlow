"""SortFlow Gate — thin plugin interface (Phase 3: MFT/K8s/SAP/HTTP/DB)."""

from __future__ import annotations

from typing import Any, Dict, Protocol


class GateInterface(Protocol):
    name: str

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        """Run a non-shell parcel via a Gate plugin."""


class NullGate:
    """Placeholder Gate that refuses execution until Phase 3 plugins land."""

    name = "gate.null"

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "parcel_run_id": parcel_run_id,
            "exit_code": 1,
            "status": "FAILED",
            "error_message": f"Gate plugin not implemented in Phase 2: {spec.get('task_type')}",
        }
