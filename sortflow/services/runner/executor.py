"""Local parcel executor — shell spawn + Gate plugin dispatch."""

from __future__ import annotations

import os
import subprocess
import time
from typing import Any, Dict, Optional

from sortflow.gates.registry import GateRegistry, default_registry


class LocalExecutor:
    """Spawn shell parcels; route non-shell types through Gate plugins."""

    def __init__(
        self,
        work_dir: str = ".",
        gates: Optional[GateRegistry] = None,
    ) -> None:
        self.work_dir = work_dir
        self.gates = gates or default_registry()

    def execute(self, dispatch: Dict[str, Any]) -> Dict[str, Any]:
        task_type = dispatch.get("task_type") or "shell"
        parcel_run_id = dispatch["parcel_run_id"]
        started = time.time()

        if task_type != "shell" and not task_type.startswith("watcher"):
            result = self.gates.execute(parcel_run_id, dispatch)
            result.setdefault("duration_ms", int((time.time() - started) * 1000))
            return result

        command = dispatch.get("command") or "/bin/true"
        env = os.environ.copy()
        env.update({str(k): str(v) for k, v in (dispatch.get("env_vars") or {}).items()})
        timeout = dispatch.get("timeout_seconds") or None
        if timeout == 0:
            timeout = None

        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=self.work_dir,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            status = "SUCCEEDED" if proc.returncode == 0 else "FAILED"
            return {
                "parcel_run_id": parcel_run_id,
                "exit_code": proc.returncode,
                "status": status,
                "error_message": (proc.stderr or "")[:2000],
                "stdout": (proc.stdout or "")[:2000],
                "duration_ms": int((time.time() - started) * 1000),
            }
        except subprocess.TimeoutExpired:
            return {
                "parcel_run_id": parcel_run_id,
                "exit_code": 124,
                "status": "TIMED_OUT",
                "error_message": "timeout",
                "duration_ms": int((time.time() - started) * 1000),
            }
