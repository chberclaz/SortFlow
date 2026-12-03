"""Phase 3 ops surface tests — Vault, Gates, Board SSE, GitOps."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest
import yaml

from sortflow.board.sse import EventBus, format_sse
from sortflow.config import EngineConfig, HubConfig, RunnerConfig
from sortflow.gates import default_registry
from sortflow.gitops.sync import GitOpsSync, sync_directory
from sortflow.services.engine.runtime import EngineRuntime
from sortflow.services.hub.app import HubApp
from sortflow.services.runner.client import RunnerClient
from sortflow.services.runner.executor import LocalExecutor
from sortflow.vault.store import FileVault, MemoryVault

ROOT = Path(__file__).resolve().parents[1]
LINES = ROOT / "fixtures" / "lines"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_phase3_vault_injection_and_file_roundtrip(tmp_path):
    path = tmp_path / "vault.yaml"
    vault = FileVault(path)
    vault.put("fin_oracle_prod_pw", "s3cr3t")
    assert path.exists()
    reloaded = FileVault(path)
    env = reloaded.inject_env(
        {"DB_PASSWORD": "${secret.fin_oracle_prod_pw}", "PLAIN": "x"}
    )
    assert env["DB_PASSWORD"] == "s3cr3t"
    assert env["PLAIN"] == "x"
    with pytest.raises(KeyError):
        reloaded.inject_env({"X": "${secret.missing}"})


def test_phase3_gate_plugins_stubs():
    reg = default_registry()
    assert set(reg.names()) >= {
        "gate.mft",
        "gate.k8s",
        "gate.sap",
        "gate.http",
        "gate.db",
    }
    ex = LocalExecutor(gates=reg)
    mft = ex.execute(
        {
            "parcel_run_id": "pr_mft",
            "task_type": "gate.mft",
            "mft": {"source": "/in/a.csv", "destination": "/out/a.csv"},
        }
    )
    assert mft["status"] == "SUCCEEDED"
    assert mft["gate"] == "gate.mft"

    http = ex.execute(
        {
            "parcel_run_id": "pr_http",
            "task_type": "gate.http",
            "http": {"url": "stub://ok", "expect_status": 200},
        }
    )
    assert http["status"] == "SUCCEEDED"

    db = ex.execute(
        {
            "parcel_run_id": "pr_db",
            "task_type": "gate.db",
            "db": {"sql": "SELECT 1"},
        }
    )
    assert db["detail"]["dry_run"] is True


def test_phase3_event_bus_sse_format():
    bus = EventBus(capacity=10)
    ev = bus.publish({"type": "signal.emitted", "name": "A"})
    framed = format_sse(ev).decode()
    assert "event: signal.emitted" in framed
    assert "data: " in framed
    assert bus.snapshot(0)[0]["name"] == "A"


def test_phase3_gitops_sync_via_hub(tmp_path):
    hub_port = _free_port()
    # Engine not required for Line deploy (definitions stay on Hub stub).
    hub = HubApp(
        HubConfig(
            host="127.0.0.1",
            port=hub_port,
            token="dev",
            engine_api_url="http://127.0.0.1:9",  # unused for /lines
        ),
        vault=MemoryVault({"fin_oracle_prod_pw": "pw"}),
    )
    hub.start(blocking=False)
    time.sleep(0.15)

    # Copy demo line into temp root
    dest = tmp_path / "lines"
    dest.mkdir()
    content = (LINES / "demo_ops.yaml").read_text(encoding="utf-8")
    (dest / "demo_ops.yaml").write_text(content, encoding="utf-8")

    results = sync_directory(str(dest), hub_url=f"http://127.0.0.1:{hub_port}", token="dev")
    assert any(r.status == "deployed" and r.line == "Demo_Ops" for r in results)

    req = urllib.request.Request(
        f"http://127.0.0.1:{hub_port}/api/v1/lines/Demo_Ops",
        headers={"Authorization": "Bearer dev"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        body = json.loads(resp.read().decode())
    assert body["line"] == "Demo_Ops"

    # In-process gitops endpoint
    req = urllib.request.Request(
        f"http://127.0.0.1:{hub_port}/api/v1/gitops/sync",
        data=json.dumps({"root": str(dest)}).encode(),
        headers={"Authorization": "Bearer dev", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        payload = json.loads(resp.read().decode())
    assert payload["results"]

    hub.stop()


def test_phase3_board_and_vault_http_and_gate_run():
    runner_port = _free_port()
    api_port = _free_port()
    hub_port = _free_port()
    vault = MemoryVault({"fin_oracle_prod_pw": "pw"})

    engine = EngineRuntime(
        EngineConfig(host="127.0.0.1", runner_port=runner_port, api_port=api_port, tick_seconds=0.1),
        vault=vault,
    )
    engine.start(blocking=False)

    runner = RunnerClient(
        RunnerConfig(
            runner_id="srv-ops-01",
            engine_host="127.0.0.1",
            engine_port=runner_port,
            heartbeat_seconds=0.4,
        )
    )
    threading.Thread(target=runner.start, kwargs={"blocking": True}, daemon=True).start()

    hub = HubApp(
        HubConfig(
            host="127.0.0.1",
            port=hub_port,
            token="dev",
            engine_api_url=f"http://127.0.0.1:{api_port}",
        ),
        vault=vault,
    )
    hub.start(blocking=False)

    deadline = time.time() + 5
    while time.time() < deadline:
        status, payload = hub.engine_request("GET", "/v1/runners")
        if status < 300 and any(i["id"] == "srv-ops-01" for i in payload.get("items", [])):
            break
        time.sleep(0.1)
    else:
        engine.stop()
        runner.stop()
        hub.stop()
        pytest.fail("runner missing")

    # Board HTML
    with urllib.request.urlopen(f"http://127.0.0.1:{hub_port}/board", timeout=5) as resp:
        html = resp.read().decode()
    assert "SortFlow Board" in html

    # Vault list / put
    req = urllib.request.Request(
        f"http://127.0.0.1:{hub_port}/api/v1/vault/secrets",
        headers={"Authorization": "Bearer dev"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        names = json.loads(resp.read().decode())["items"]
    assert any(n["name"] == "fin_oracle_prod_pw" for n in names)

    # Inject gate.http parcel through Hub
    req = urllib.request.Request(
        f"http://127.0.0.1:{hub_port}/api/v1/runs/inject",
        data=json.dumps(
            {
                "name": "http_health",
                "runner": "srv-ops-01",
                "task_type": "gate.http",
                "command": "stub://health",
                "http": {"url": "stub://health", "expect_status": 200},
            }
        ).encode(),
        headers={"Authorization": "Bearer dev", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        injected = json.loads(resp.read().decode())
    run_id = injected["parcel_run_id"]

    final = None
    deadline = time.time() + 8
    while time.time() < deadline:
        with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/v1/runs", timeout=2) as resp:
            items = json.loads(resp.read().decode())["items"]
        match = next((i for i in items if i["parcel_run_id"] == run_id), None)
        if match and match["state"] in {"SUCCEEDED", "FAILED", "QUARANTINED"}:
            final = match["state"]
            break
        time.sleep(0.15)

    # Gates catalog
    with urllib.request.urlopen(
        urllib.request.Request(
            f"http://127.0.0.1:{hub_port}/api/v1/gates",
            headers={"Authorization": "Bearer dev"},
        ),
        timeout=5,
    ) as resp:
        gates = json.loads(resp.read().decode())["items"]

    engine.stop()
    runner.stop()
    hub.stop()

    assert final == "SUCCEEDED"
    assert len(gates) >= 5
