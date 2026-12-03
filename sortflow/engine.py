"""In-memory SortFlow mini-engine (TS-03).

Supports signals, exclusive locks, retries, quarantine, and bypass.
Shared locks / quotas are stubbed for forward compatibility.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set


@dataclass
class ParcelRun:
    run_id: str
    parcel_id: str
    state: str = "WAITING_DEPS"
    wait_signals: List[str] = field(default_factory=list)
    emit_signals: List[str] = field(default_factory=list)
    locks: List[str] = field(default_factory=list)
    # Optional lock modes: name -> "exclusive" | "shared" (default exclusive).
    lock_modes: Dict[str, str] = field(default_factory=dict)
    max_attempts: int = 1
    attempts: int = 0
    route_on_fail: str = "quarantine"
    # Shared-lock capacity bookkeeping (Phase 1 stub).
    quotas: Dict[str, int] = field(default_factory=dict)


class SortFlowMiniEngine:
    """Deterministic in-memory scheduler for verification tests."""

    def __init__(self) -> None:
        self.signals: Set[str] = set()
        # Exclusive: lock_name -> holder run_id
        self.active_locks: Dict[str, str] = {}
        # Shared: lock_name -> set of holder run_ids
        self.shared_locks: Dict[str, Set[str]] = {}
        # Quota pools: name -> remaining capacity
        self.quotas: Dict[str, int] = {}
        self.runs: Dict[str, ParcelRun] = {}
        self.vars: Dict[str, str] = {}
        self.trace: List[dict] = []

    def submit(self, run: ParcelRun) -> None:
        self.runs[run.run_id] = run
        self._trace(run.run_id, "SUBMITTED", run.state)
        self.evaluate()

    def add_signal(self, sig: str) -> None:
        self.signals.add(sig)
        self._trace(None, "SIGNAL_ADD", sig)
        self.evaluate()

    def set_quota(self, name: str, capacity: int) -> None:
        self.quotas[name] = capacity

    def evaluate(self) -> None:
        # Iterate in insertion order for deterministic serialization.
        for run in self.runs.values():
            if run.state != "WAITING_DEPS":
                continue
            if not all(s in self.signals for s in run.wait_signals):
                continue
            if not self._can_acquire_locks(run):
                continue
            if not self._can_acquire_quotas(run):
                continue
            self._acquire_locks(run)
            self._acquire_quotas(run)
            run.attempts += 1
            run.state = "RUNNING"
            self._trace(run.run_id, "DISPATCHED", "RUNNING")

    def complete(self, run_id: str, exit_code: int) -> None:
        run = self.runs[run_id]
        self._release_locks(run_id)
        self._release_quotas(run)

        if exit_code == 0:
            run.state = "SUCCEEDED"
            for sig in run.emit_signals:
                self.signals.add(sig)
            self._trace(run_id, "SUCCEEDED", exit_code)
            self.evaluate()
        else:
            if run.attempts < run.max_attempts:
                run.state = "WAITING_DEPS"
                self._trace(run_id, "RETRY", run.attempts)
                self.evaluate()
            else:
                run.state = "QUARANTINED" if run.route_on_fail == "quarantine" else "FAILED"
                self._trace(run_id, run.state, exit_code)

    def bypass(self, run_id: str) -> None:
        run = self.runs[run_id]
        self._release_locks(run_id)
        self._release_quotas(run)
        run.state = "BYPASSED_OK"
        for sig in run.emit_signals:
            self.signals.add(sig)
        self._trace(run_id, "BYPASSED_OK", None)
        self.evaluate()

    # ------------------------------------------------------------------
    # Lock helpers
    # ------------------------------------------------------------------

    def _mode(self, run: ParcelRun, lock: str) -> str:
        return run.lock_modes.get(lock, "exclusive")

    def _can_acquire_locks(self, run: ParcelRun) -> bool:
        for lk in run.locks:
            mode = self._mode(run, lk)
            if mode == "shared":
                # Shared blocked only by an exclusive holder.
                if lk in self.active_locks:
                    return False
            else:
                # Exclusive blocked by any exclusive or shared holders.
                if lk in self.active_locks:
                    return False
                if self.shared_locks.get(lk):
                    return False
        return True

    def _acquire_locks(self, run: ParcelRun) -> None:
        for lk in run.locks:
            mode = self._mode(run, lk)
            if mode == "shared":
                self.shared_locks.setdefault(lk, set()).add(run.run_id)
            else:
                self.active_locks[lk] = run.run_id

    def _release_locks(self, run_id: str) -> None:
        for lk in list(self.active_locks.keys()):
            if self.active_locks[lk] == run_id:
                del self.active_locks[lk]
        for lk, holders in list(self.shared_locks.items()):
            holders.discard(run_id)
            if not holders:
                del self.shared_locks[lk]

    def _can_acquire_quotas(self, run: ParcelRun) -> bool:
        for name, need in run.quotas.items():
            if self.quotas.get(name, 0) < need:
                return False
        return True

    def _acquire_quotas(self, run: ParcelRun) -> None:
        for name, need in run.quotas.items():
            self.quotas[name] = self.quotas.get(name, 0) - need

    def _release_quotas(self, run: ParcelRun) -> None:
        for name, need in run.quotas.items():
            self.quotas[name] = self.quotas.get(name, 0) + need

    def _trace(self, run_id: Optional[str], event: str, detail) -> None:
        self.trace.append({"run_id": run_id, "event": event, "detail": detail})
