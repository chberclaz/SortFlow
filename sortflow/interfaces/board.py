"""SortFlow Board — thin interface (Phase 3 will add SSE console)."""

from __future__ import annotations

from typing import Any, Dict, List, Protocol


class BoardInterface(Protocol):
    def publish_event(self, event: Dict[str, Any]) -> None:
        """Push a live event toward Board clients (SSE in Phase 3)."""

    def snapshot(self) -> List[Dict[str, Any]]:
        """Return buffered events for Hub/Board pollers."""


class NullBoard:
    """No-op Board used by Phase 2 skeletons."""

    def __init__(self) -> None:
        self._events: List[Dict[str, Any]] = []

    def publish_event(self, event: Dict[str, Any]) -> None:
        self._events.append(event)

    def snapshot(self) -> List[Dict[str, Any]]:
        return list(self._events)
