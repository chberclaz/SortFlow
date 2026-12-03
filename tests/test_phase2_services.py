"""Phase 2 control-plane skeleton smoke tests."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request

import pytest

from sortflow.config import EngineConfig, HubConfig, RunnerConfig
from sortflow.interfaces import NullBoard, NullGate, NullVault
from sortflow.services.engine.runtime import EngineRuntime
from sortflow.services.hub.app import HubApp
from sortflow.services.protocol import encode_message, recv_one, send_msg
from sortflow.services.runner.client import RunnerClient
from sortflow.services.runner.executor import LocalExecutor


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_phase2_thin_interfaces():
    board = NullBoard()
    board.publish_event({"type": "test"})
    assert board.snapshot()[0]["type"] == "test"
    vault = NullVault()
    assert vault.inject_env({"PW": "${secret.db}"})["PW"] == "<unresolved:db>"
    gate = NullGate()
    assert gate.execute("pr_1", {"task_type": "gate.mft"})["status"] == "FAILED"


def test_phase2_local_executor_shell():
    result = LocalExecutor().execute(
        {"parcel_run_id": "pr_x", "task_type": "shell", "command": "/bin/echo ok"}
    )
    assert result["status"] == "SUCCEEDED"
    assert result["exit_code"] == 0


def test_phase2_hub_engine_runner_roundtrip():
    runner_port = _free_port()
    api_port = _free_port()
    hub_port = _free_port()

    engine = EngineRuntime(
        EngineConfig(
            host="127.0.0.1",
            runner_port=runner_port,
            api_port=api_port,
            tick_seconds=0.1,
        )
    )
    engine.start(blocking=False)

    runner = RunnerClient(
        RunnerConfig(
            runner_id="srv-test-01",
            engine_host="127.0.0.1",
            engine_port=runner_port,
            heartbeat_seconds=0.5,
        )
    )
    threading.Thread(target=runner.start, kwargs={"blocking": True}, daemon=True).start()

    hub = HubApp(
        HubConfig(
            host="127.0.0.1",
            port=hub_port,
            token="dev",
            engine_api_url=f"http://127.0.0.1:{api_port}",
        )
    )
    hub.start(blocking=False)

    # Wait for runner registration
    deadline = time.time() + 5
    while time.time() < deadline:
        with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/v1/runners", timeout=2) as resp:
            items = json.loads(resp.read().decode())["items"]
        if any(i["id"] == "srv-test-01" for i in items):
            break
        time.sleep(0.1)
    else:
        engine.stop()
        runner.stop()
        hub.stop()
        pytest.fail("runner did not register")

    # Deploy line via Hub stub path
    line = (
        "apiVersion: sortflow/v1\n"
        "kind: Line\n"
        "metadata:\n"
        "  name: Phase2_Demo\n"
        "parcels:\n"
        "  - id: hello\n"
        "    runner: srv-test-01\n"
        "    command: \"/bin/echo phase2\"\n"
    )
    req = urllib.request.Request(
        f"http://127.0.0.1:{hub_port}/api/v1/lines",
        data=json.dumps({"format": "yaml", "content": line}).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer dev",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        assert resp.status == 201

    # Inject parcel through Hub → Engine → Runner
    req = urllib.request.Request(
        f"http://127.0.0.1:{hub_port}/api/v1/runs/inject",
        data=json.dumps(
            {
                "name": "hello",
                "runner": "srv-test-01",
                "command": "/bin/echo phase2",
            }
        ).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer dev",
            "Idempotency-Key": "phase2-smoke-1",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        injected = json.loads(resp.read().decode())
    run_id = injected["parcel_run_id"]

    deadline = time.time() + 8
    final_state = None
    while time.time() < deadline:
        with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/v1/runs", timeout=2) as resp:
            items = json.loads(resp.read().decode())["items"]
        match = next((i for i in items if i["parcel_run_id"] == run_id), None)
        if match and match["state"] in {"SUCCEEDED", "FAILED", "QUARANTINED"}:
            final_state = match["state"]
            break
        time.sleep(0.15)

    engine.stop()
    runner.stop()
    hub.stop()

    assert final_state == "SUCCEEDED"


def test_phase2_protocol_framing_roundtrip():
    port = _free_port()
    received = {}

    def server():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", port))
            srv.listen(1)
            conn, _ = srv.accept()
            with conn:
                msg = recv_one(conn)
                received.update(msg)
                send_msg(conn, {"type": "ack", "ok": True})

    t = threading.Thread(target=server, daemon=True)
    t.start()
    time.sleep(0.05)
    with socket.create_connection(("127.0.0.1", port), timeout=2) as sock:
        send_msg(sock, {"type": "hello", "n": 1})
        ack = recv_one(sock)
    t.join(timeout=2)
    assert received == {"type": "hello", "n": 1}
    assert ack["ok"] is True
    # encode_message is covered indirectly; keep import used
    assert encode_message({"a": 1}).startswith(b"\x00")
