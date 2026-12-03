"""Thread-safe event bus for Board SSE clients."""

from __future__ import annotations

import itertools
import json
import threading
import time
from typing import Any, Dict, Iterator, List, Optional


class EventBus:
    """Ring-buffered event bus with per-subscriber queues for SSE."""

    def __init__(self, capacity: int = 500) -> None:
        self.capacity = capacity
        self._events: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._seq = itertools.count(1)
        self._waiters: List[threading.Event] = []

    def publish(self, event: Dict[str, Any]) -> Dict[str, Any]:
        payload = {
            "id": next(self._seq),
            "ts": time.time(),
            **event,
        }
        with self._lock:
            self._events.append(payload)
            if len(self._events) > self.capacity:
                self._events = self._events[-self.capacity :]
            waiters = list(self._waiters)
        for w in waiters:
            w.set()
        return payload

    def snapshot(self, after_id: int = 0) -> List[Dict[str, Any]]:
        with self._lock:
            return [e for e in self._events if int(e.get("id", 0)) > after_id]

    def subscribe(self, after_id: int = 0, timeout: float = 15.0) -> Iterator[Dict[str, Any]]:
        """Yield new events; blocks up to ``timeout`` when idle (for SSE loops)."""
        last = after_id
        while True:
            batch = self.snapshot(last)
            if batch:
                for ev in batch:
                    last = int(ev["id"])
                    yield ev
                continue
            waiter = threading.Event()
            with self._lock:
                self._waiters.append(waiter)
            waiter.wait(timeout=timeout)
            with self._lock:
                if waiter in self._waiters:
                    self._waiters.remove(waiter)
            # Heartbeat opportunity for caller when no events.
            if not self.snapshot(last):
                yield {"id": last, "type": "heartbeat", "ts": time.time()}


def format_sse(event: Dict[str, Any]) -> bytes:
    event_id = event.get("id", 0)
    etype = event.get("type", "message")
    data = json.dumps(event, default=str)
    return f"id: {event_id}\nevent: {etype}\ndata: {data}\n\n".encode("utf-8")
