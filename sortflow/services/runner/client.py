"""Outbound Runner client — mirrors RunnerControlService.Connect."""

from __future__ import annotations

import socket
import threading
import time
from typing import Optional

from sortflow.config import RunnerConfig
from sortflow.services.protocol import decode_messages, send_msg
from sortflow.services.runner.executor import LocalExecutor


class RunnerClient:
    def __init__(self, config: Optional[RunnerConfig] = None) -> None:
        self.config = config or RunnerConfig.from_env()
        self.executor = LocalExecutor(self.config.work_dir)
        self._stop = threading.Event()
        self._sock: Optional[socket.socket] = None

    def start(self, blocking: bool = True) -> None:
        while not self._stop.is_set():
            try:
                self._session()
            except (ConnectionError, OSError) as exc:
                print(f"sf-runner reconnecting after error: {exc}", flush=True)
                self._stop.wait(2.0)
            if not blocking:
                break

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass

    def _session(self) -> None:
        sock = socket.create_connection(
            (self.config.engine_host, self.config.engine_port), timeout=10
        )
        self._sock = sock
        sock.settimeout(1.0)
        send_msg(sock, {"type": "register", "runner_id": self.config.runner_id})
        buf = bytearray()
        last_hb = 0.0
        print(
            f"sf-runner {self.config.runner_id} connected to "
            f"{self.config.engine_host}:{self.config.engine_port}",
            flush=True,
        )
        try:
            while not self._stop.is_set():
                now = time.time()
                if now - last_hb >= self.config.heartbeat_seconds:
                    send_msg(
                        sock,
                        {
                            "type": "heartbeat",
                            "runner_id": self.config.runner_id,
                            "cpu_load": 0.0,
                        },
                    )
                    last_hb = now
                try:
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise ConnectionError("engine closed connection")
                    buf.extend(chunk)
                    for msg in decode_messages(buf):
                        self._handle(sock, msg)
                except socket.timeout:
                    continue
        finally:
            try:
                sock.close()
            except OSError:
                pass
            self._sock = None

    def _handle(self, sock: socket.socket, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "registered":
            return
        if kind == "directive" and msg.get("directive") == "dispatch":
            dispatch = msg.get("dispatch") or {}
            run_id = dispatch.get("parcel_run_id")
            send_msg(sock, {"type": "parcel_started", "parcel_run_id": run_id})
            result = self.executor.execute(dispatch)
            send_msg(
                sock,
                {
                    "type": "parcel_completed",
                    "parcel_run_id": result["parcel_run_id"],
                    "exit_code": result["exit_code"],
                    "status": result["status"],
                    "error_message": result.get("error_message") or "",
                    "duration_ms": result.get("duration_ms") or 0,
                },
            )
            return
        if kind == "directive" and msg.get("directive") == "ping":
            send_msg(sock, {"type": "heartbeat", "runner_id": self.config.runner_id, "cpu_load": 0.0})
            return
        if kind == "directive" and msg.get("directive") == "kill":
            # Skeleton: acknowledge only; process kill lands with full Runner.
            return
