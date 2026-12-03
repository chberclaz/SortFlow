"""JSON framing for the Engine↔Runner control channel.

Mirrors ``sortflow.runner.v1.RunnerControlService`` (see
``protos/sortflow/runner/v1/runner.proto``). Phase 2 uses length-prefixed JSON
over TCP; a real mTLS gRPC transport lands with the Go services.
"""

from __future__ import annotations

import json
import struct
from typing import Any, Dict, Optional
from dataclasses import asdict, is_dataclass


HEADER = struct.Struct("!I")


def encode_message(payload: Dict[str, Any]) -> bytes:
    body = json.dumps(payload, separators=(",", ":"), default=_json_default).encode("utf-8")
    return HEADER.pack(len(body)) + body


def _json_default(obj: Any) -> Any:
    if is_dataclass(obj):
        return asdict(obj)
    raise TypeError(f"Object of type {type(obj)!r} is not JSON serializable")


def decode_messages(buffer: bytearray) -> list[Dict[str, Any]]:
    """Pull complete frames from a growing receive buffer."""
    out: list[Dict[str, Any]] = []
    while True:
        if len(buffer) < HEADER.size:
            break
        (length,) = HEADER.unpack_from(buffer, 0)
        if len(buffer) < HEADER.size + length:
            break
        start = HEADER.size
        end = start + length
        raw = bytes(buffer[start:end])
        del buffer[:end]
        out.append(json.loads(raw.decode("utf-8")))
    return out


def recv_one(sock, buffer: Optional[bytearray] = None) -> Dict[str, Any]:
    """Blocking read of one framed message."""
    buf = buffer if buffer is not None else bytearray()
    while True:
        msgs = decode_messages(buf)
        if msgs:
            # Put leftovers back — only first message returned.
            # decode_messages already consumed from buf.
            if len(msgs) > 1:
                # Re-queue extras by re-encoding (rare for blocking path).
                for extra in reversed(msgs[1:]):
                    framed = encode_message(extra)
                    buf[0:0] = framed
            return msgs[0]
        chunk = sock.recv(65536)
        if not chunk:
            raise ConnectionError("socket closed")
        buf.extend(chunk)


def send_msg(sock, payload: Dict[str, Any]) -> None:
    sock.sendall(encode_message(payload))
