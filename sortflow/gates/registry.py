"""Gate plugin registry used by the Runner executor."""

from __future__ import annotations

from typing import Any, Dict, Protocol

from sortflow.gates.db import DbGate
from sortflow.gates.http_gate import HttpGate
from sortflow.gates.k8s import K8sGate
from sortflow.gates.mft import MftGate
from sortflow.gates.sap import SapGate


class GatePlugin(Protocol):
    name: str

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        ...


class GateRegistry:
    def __init__(self) -> None:
        self._plugins: Dict[str, GatePlugin] = {}

    def register(self, plugin: GatePlugin) -> None:
        self._plugins[plugin.name] = plugin
        # Also accept short aliases: mft, k8s, sap, http, db
        short = plugin.name.split(".", 1)[-1]
        self._plugins[short] = plugin

    def get(self, task_type: str) -> GatePlugin | None:
        return self._plugins.get(task_type)

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        task_type = spec.get("task_type") or ""
        plugin = self.get(task_type)
        if plugin is None:
            return {
                "parcel_run_id": parcel_run_id,
                "exit_code": 1,
                "status": "FAILED",
                "error_message": f"No Gate plugin registered for task_type={task_type!r}",
                "duration_ms": 0,
            }
        return plugin.execute(parcel_run_id, spec)

    def names(self) -> list[str]:
        return sorted({p.name for p in self._plugins.values()})


def default_registry() -> GateRegistry:
    reg = GateRegistry()
    for plugin in (MftGate(), K8sGate(), SapGate(), HttpGate(), DbGate()):
        reg.register(plugin)
    return reg
