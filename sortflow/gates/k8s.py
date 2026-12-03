"""gate.k8s — Kubernetes Job/Pod orchestration stub."""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict

from sortflow.gates.base import fail_result, ok_result


class K8sGate:
    name = "gate.k8s"

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        started = time.time()
        k8s = spec.get("k8s") or {}
        image = k8s.get("image") or spec.get("command")
        if not image:
            return fail_result(parcel_run_id, self.name, "k8s.image required", started)
        job_name = k8s.get("job_name") or f"sf-{parcel_run_id[-8:]}"
        return ok_result(
            parcel_run_id,
            self.name,
            {
                "job_name": job_name,
                "namespace": k8s.get("namespace") or "default",
                "image": image,
                "uid": str(uuid.uuid4()),
                "phase": "Succeeded",
            },
            started,
        )
