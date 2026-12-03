"""gate.http — Idempotent REST/Webhook execution stub with JSONPath-ish asserts."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict

from sortflow.gates.base import fail_result, ok_result


class HttpGate:
    name = "gate.http"

    def execute(self, parcel_run_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        started = time.time()
        http = spec.get("http") or {}
        url = http.get("url") or spec.get("command")
        method = (http.get("method") or "GET").upper()
        if not url:
            return fail_result(parcel_run_id, self.name, "http.url required", started)

        # Stub mode: urls starting with stub:// never hit the network.
        if url.startswith("stub://"):
            expect = int(http.get("expect_status") or 200)
            return ok_result(
                parcel_run_id,
                self.name,
                {"url": url, "method": method, "status": expect, "body": {"ok": True}},
                started,
            )

        body = http.get("body")
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json", **(http.get("headers") or {})}
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=float(http.get("timeout") or 10)) as resp:
                raw = resp.read().decode("utf-8")
                status = resp.status
        except urllib.error.HTTPError as exc:
            return fail_result(
                parcel_run_id,
                self.name,
                f"HTTP {exc.code}: {exc.reason}",
                started,
            )
        except urllib.error.URLError as exc:
            return fail_result(parcel_run_id, self.name, str(exc.reason), started)

        expect = http.get("expect_status")
        if expect is not None and int(expect) != status:
            return fail_result(
                parcel_run_id,
                self.name,
                f"expected status {expect}, got {status}",
                started,
            )
        return ok_result(
            parcel_run_id,
            self.name,
            {"url": url, "method": method, "status": status, "body_preview": raw[:500]},
            started,
        )
