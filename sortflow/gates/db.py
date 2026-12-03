"""gate.db — Parameterized SQL / stored procedure stub."""

from __future__ import annotations

import time
from typing import Any, Dict

from sortflow.gates.base import fail_result, ok_result


class DbGate:
    name = "gate.db"

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        started = time.time()
        db = spec.get("db") or {}
        sql = db.get("sql") or db.get("procedure") or spec.get("command")
        if not sql:
            return fail_result(parcel_run_id, self.name, "db.sql/procedure required", started)
        # Stub: do not open a real DB connection; report a successful dry-run.
        return ok_result(
            parcel_run_id,
            self.name,
            {
                "sql": sql,
                "rows_affected": int(db.get("rows_affected") or 1),
                "conn_profile": db.get("conn_profile") or "default",
                "dry_run": True,
            },
            started,
        )
