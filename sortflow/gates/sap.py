"""gate.sap — SAP RFC/BAPI background job stub."""

from __future__ import annotations

import time
from typing import Any, Dict

from sortflow.gates.base import fail_result, ok_result


class SapGate:
    name = "gate.sap"

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        started = time.time()
        sap = spec.get("sap") or {}
        bapi = sap.get("bapi") or sap.get("rfc") or spec.get("command")
        if not bapi:
            return fail_result(parcel_run_id, self.name, "sap.bapi/rfc required", started)
        return ok_result(
            parcel_run_id,
            self.name,
            {
                "bapi": bapi,
                "system": sap.get("system") or "ERP",
                "job_count": int(sap.get("job_count") or 1),
                "spool_id": sap.get("spool_id") or f"SPOOL-{parcel_run_id[-6:]}",
            },
            started,
        )
