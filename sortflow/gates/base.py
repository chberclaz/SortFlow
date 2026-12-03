"""Shared Gate plugin helpers."""

from __future__ import annotations

import time
from typing import Any, Dict


def ok_result(
    parcel_run_id: str,
    gate: str,
    detail: Dict[str, Any],
    started: float,
) -> Dict[str, Any]:
    return {
        "parcel_run_id": parcel_run_id,
        "exit_code": 0,
        "status": "SUCCEEDED",
        "error_message": "",
        "gate": gate,
        "detail": detail,
        "duration_ms": int((time.time() - started) * 1000),
    }


def fail_result(
    parcel_run_id: str,
    gate: str,
    message: str,
    started: float,
) -> Dict[str, Any]:
    return {
        "parcel_run_id": parcel_run_id,
        "exit_code": 1,
        "status": "FAILED",
        "error_message": message,
        "gate": gate,
        "detail": {},
        "duration_ms": int((time.time() - started) * 1000),
    }
