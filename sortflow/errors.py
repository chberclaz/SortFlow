"""Structured SortFlow error codes (SF_ERR_*)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional
import itertools
import time


_request_counter = itertools.count(1)


def new_request_id() -> str:
    """Generate a lightweight request id for error envelopes."""
    return f"req_{int(time.time())}_{next(_request_counter):04d}"


@dataclass
class SortFlowError:
    """Canonical SF_ERR_* envelope used by REST stubs and validators."""

    code: str
    message: str
    details: Dict[str, Any] = field(default_factory=dict)
    request_id: str = field(default_factory=new_request_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
                "request_id": self.request_id,
            }
        }


# Well-known codes referenced by the Phase 1 suite and API contracts.
SF_ERR_SCHEMA = "SF_ERR_SCHEMA"
SF_ERR_LEGACY_VAR = "SF_ERR_LEGACY_VAR"
SF_ERR_EMPTY_LINE = "SF_ERR_EMPTY_LINE"
SF_ERR_DUP_PARCEL = "SF_ERR_DUP_PARCEL"
SF_ERR_DAG_CYCLE = "SF_ERR_DAG_CYCLE"
SF_ERR_ORPHAN_SIGNAL = "SF_ERR_ORPHAN_SIGNAL"
SF_ERR_IDEMPOTENCY_CONFLICT = "SF_ERR_IDEMPOTENCY_CONFLICT"
SF_ERR_NOT_FOUND = "SF_ERR_NOT_FOUND"
SF_ERR_INVALID_ACTION = "SF_ERR_INVALID_ACTION"
SF_ERR_UNAUTHORIZED = "SF_ERR_UNAUTHORIZED"


class SortFlowValidationError(Exception):
    """Raised by the Line YAML compiler / DAG validator."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(f"[{code}] {message}")

    def to_envelope(self, request_id: Optional[str] = None) -> Dict[str, Any]:
        err = SortFlowError(
            code=self.code,
            message=self.message,
            details=self.details,
            request_id=request_id or new_request_id(),
        )
        return err.to_dict()
