"""gate.mft — Managed File Transfer stub (SFTP/FTPS/S3/SMB)."""

from __future__ import annotations

import time
from typing import Any, Dict

from sortflow.gates.base import fail_result, ok_result


class MftGate:
    name = "gate.mft"

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        started = time.time()
        mft = spec.get("mft") or spec.get("watch") or {}
        source = mft.get("source") or spec.get("command") or ""
        dest = mft.get("destination") or mft.get("dest") or ""
        if not source:
            return fail_result(parcel_run_id, self.name, "mft.source required", started)
        # Stub: pretend transfer + checksum succeeded.
        return ok_result(
            parcel_run_id,
            self.name,
            {
                "source": source,
                "destination": dest,
                "bytes_transferred": int(mft.get("bytes") or 1024),
                "checksum": mft.get("checksum") or "sha256:stub",
                "protocol": mft.get("protocol") or "sftp",
            },
            started,
        )
