"""SortFlow verification suite TS-01 … TS-05 (spec v6)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from sortflow.api import (
    DispatchParcelRequest,
    SortFlowGrpcStub,
    SortFlowRestStub,
)
from sortflow.cli import SF_SHIM_MAP, translate_ctm_cli
from sortflow.compiler import SortFlowValidationError, validate_line_yaml
from sortflow.engine import ParcelRun, SortFlowMiniEngine
from sortflow.errors import SF_ERR_DAG_CYCLE, SF_ERR_IDEMPOTENCY_CONFLICT, SF_ERR_LEGACY_VAR
from sortflow.migrator import migrate_ctm_xml, sanitize_autoedit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


# ==============================================================================
# TS-01: YAML Schema & DAG Compiler Tests
# ==============================================================================

def test_ts01_valid_dag_and_cycle_detection():
    valid_yaml = """
    apiVersion: sortflow/v1
    kind: Line
    metadata:
      name: Valid_Line
    parcels:
      - id: step_a
        runner: srv-01
        command: "/bin/true"
        on_success:
          emit_signals: ["A_DONE"]
      - id: step_b
        runner: srv-01
        wait_for_signals: ["A_DONE"]
        command: "/bin/true"
    """
    parsed = validate_line_yaml(valid_yaml)
    assert parsed["metadata"]["name"] == "Valid_Line"

    cyclic_yaml = """
    apiVersion: sortflow/v1
    kind: Line
    metadata:
      name: Cyclic_Line
    parcels:
      - id: step_a
        runner: srv-01
        wait_for_signals: ["B_DONE"]
        command: "/bin/true"
        on_success:
          emit_signals: ["A_DONE"]
      - id: step_b
        runner: srv-01
        wait_for_signals: ["A_DONE"]
        command: "/bin/true"
        on_success:
          emit_signals: ["B_DONE"]
    """
    with pytest.raises(SortFlowValidationError) as exc:
        validate_line_yaml(cyclic_yaml)
    assert exc.value.code == SF_ERR_DAG_CYCLE


def test_ts01_rejects_unmigrated_autoedit_variables():
    bad_yaml = """
    apiVersion: sortflow/v1
    kind: Line
    metadata:
      name: Unmigrated_Vars
    parcels:
      - id: step_a
        runner: srv-01
        command: "/opt/run.sh %%ODATE"
    """
    with pytest.raises(SortFlowValidationError) as exc:
        validate_line_yaml(bad_yaml)
    assert exc.value.code == SF_ERR_LEGACY_VAR


def test_ts01_rejects_bad_schema_and_duplicate_parcels():
    with pytest.raises(SortFlowValidationError) as exc:
        validate_line_yaml("apiVersion: sortflow/v1\nkind: NotALine\n")
    assert exc.value.code == "SF_ERR_SCHEMA"

    dup = """
    apiVersion: sortflow/v1
    kind: Line
    metadata:
      name: Dup
    parcels:
      - id: same
        runner: srv-01
        command: "/bin/true"
      - id: same
        runner: srv-01
        command: "/bin/true"
    """
    with pytest.raises(SortFlowValidationError) as exc:
        validate_line_yaml(dup)
    assert exc.value.code == "SF_ERR_DUP_PARCEL"


# ==============================================================================
# TS-02: CLI & Legacy Utility Parity Tests
# ==============================================================================

def test_ts02_ctm_cli_translations():
    assert (
        translate_ctm_cli("ctmorder -FOLDER FIN_DAILY -NAME INGEST -ODATE 2026-12-03 -FORCE")
        == "sf dispatch --line FIN_DAILY --parcel INGEST --bdate 2026-12-03 --force"
    )
    assert (
        translate_ctm_cli(
            "ctmcreate -JOBNAME FIX_01 -NODEID srv-02 -OWNER svc_app "
            "-CMDLINE /bin/fix.sh -INCOND S1 -OUTCOND S2"
        )
        == (
            "sf inject --name FIX_01 --runner srv-02 --cmd /bin/fix.sh "
            "--run-as svc_app --wait-signal S1 --emit-signal S2"
        )
    )
    assert (
        translate_ctm_cli(r"ctmvar -ACTION SET -VAR %%\FIN\CUTOFF -VAREXPR 1800")
        == "sf var set CUTOFF 1800 --pool FIN"
    )
    assert (
        translate_ctm_cli("ctmfw -FILE /in/data.csv -MINSIZE 512 -MONINT 10")
        == "sf watch --path /in/data.csv --min-size 512 --stable-for 10"
    )


def test_ts02_shim_map_covers_core_utilities():
    for util in ("ctmorder", "ctmcreate", "ctmpsm", "ctmcontb", "ctmvar", "ctmfw"):
        assert util in SF_SHIM_MAP
        assert SF_SHIM_MAP[util]["wrapper"].startswith("sf_")


def test_ts02_psm_and_contb_translations():
    assert translate_ctm_cli("ctmpsm -LISTALL") == "sf status"
    assert translate_ctm_cli("ctmpsm -UPDATE pr_1 -FORCEOK") == "sf bypass pr_1"
    assert translate_ctm_cli("ctmcontb -ADD READY") == "sf signal add READY"


# ==============================================================================
# TS-03: Engine State Machine, Locks & Quarantine Triage Tests
# ==============================================================================

def test_ts03_engine_triage_quarantine_and_bypass():
    engine = SortFlowMiniEngine()
    p1 = ParcelRun(
        "pr_1", "ingest", wait_signals=["FILE_OK"], emit_signals=["INGEST_OK"], max_attempts=2
    )
    p2 = ParcelRun("pr_2", "report", wait_signals=["INGEST_OK"])
    engine.submit(p1)
    engine.submit(p2)

    assert p1.state == "WAITING_DEPS"
    engine.add_signal("FILE_OK")
    assert p1.state == "RUNNING"
    assert p1.attempts == 1

    # First failure triggers automatic retry
    engine.complete("pr_1", exit_code=1)
    assert p1.state == "RUNNING"
    assert p1.attempts == 2

    # Second failure exhausts retries and routes to QUARANTINED
    engine.complete("pr_1", exit_code=1)
    assert p1.state == "QUARANTINED"
    assert p2.state == "WAITING_DEPS"

    # Operator executes `sf bypass pr_1` -> downstream p2 unblocks
    engine.bypass("pr_1")
    assert p1.state == "BYPASSED_OK"
    assert p2.state == "RUNNING"


def test_ts03_exclusive_lock_serialization():
    engine = SortFlowMiniEngine()
    p1 = ParcelRun("pr_a", "db_load_1", locks=["DB_LOCK"])
    p2 = ParcelRun("pr_b", "db_load_2", locks=["DB_LOCK"])
    engine.submit(p1)
    engine.submit(p2)

    assert p1.state == "RUNNING"
    assert p2.state == "WAITING_DEPS"

    engine.complete("pr_a", exit_code=0)
    assert p1.state == "SUCCEEDED"
    assert p2.state == "RUNNING"


# ==============================================================================
# TS-04: REST API & gRPC Contracts
# ==============================================================================

def test_ts04_rest_validate_and_error_envelope():
    api = SortFlowRestStub()
    good = """
    apiVersion: sortflow/v1
    kind: Line
    metadata:
      name: Api_Line
    parcels:
      - id: a
        runner: srv-01
        command: "/bin/true"
    """
    ok = api.request("POST", "/api/v1/lines/validate", body={"format": "yaml", "content": good})
    assert ok.status == 200
    assert ok.body["valid"] is True

    bad = api.request(
        "POST",
        "/api/v1/lines/validate",
        body={"format": "yaml", "content": "apiVersion: x\nkind: Line\n"},
    )
    assert bad.status == 400
    assert "error" in bad.body
    assert bad.body["error"]["code"] == "SF_ERR_SCHEMA"
    assert "request_id" in bad.body["error"]


def test_ts04_idempotency_key_deduplication():
    api = SortFlowRestStub()
    payload = {
        "name": "adhoc",
        "runner": "srv-01",
        "command": "/bin/true",
        "bdate": "2026-12-03",
    }
    headers = {"Idempotency-Key": "idem-001"}
    first = api.request("POST", "/api/v1/runs/inject", body=payload, headers=headers)
    second = api.request("POST", "/api/v1/runs/inject", body=payload, headers=headers)
    assert first.status == 201
    assert second.status == 201
    assert first.body["parcel_run_id"] == second.body["parcel_run_id"]
    assert len(api.runs) == 1

    conflict = api.request(
        "POST",
        "/api/v1/runs/inject",
        body={**payload, "name": "other"},
        headers=headers,
    )
    assert conflict.status == 409
    assert conflict.body["error"]["code"] == SF_ERR_IDEMPOTENCY_CONFLICT


def test_ts04_grpc_dispatch_parcel_completed_roundtrip():
    grpc = SortFlowGrpcStub()
    req = DispatchParcelRequest(
        parcel_run_id="pr_7741",
        task_type="shell",
        command="/bin/true",
        run_as="svc_ops",
        timeout_seconds=30,
    )
    completed = grpc.roundtrip_dispatch(req, exit_code=0, duration_ms=12)
    assert completed.parcel_run_id == "pr_7741"
    assert completed.status == "SUCCEEDED"
    assert completed.exit_code == 0
    assert grpc.completed["pr_7741"].duration_ms == 12


def test_ts04_dispatch_endpoint_and_sse_ordering():
    api = SortFlowRestStub()
    line_yaml = """
    apiVersion: sortflow/v1
    kind: Line
    metadata:
      name: Daily_Fin
    parcels:
      - id: a
        runner: srv-01
        command: "/bin/true"
      - id: b
        runner: srv-01
        command: "/bin/true"
    """
    deployed = api.request("POST", "/api/v1/lines", body={"format": "yaml", "content": line_yaml})
    assert deployed.status == 201
    assert deployed.body["version"] == 1

    disp = api.request(
        "POST",
        "/api/v1/runs/dispatch",
        body={"line": "Daily_Fin", "bdate": "2026-12-03", "force": True},
    )
    assert disp.status == 202
    assert disp.body["parcels_created"] == 2

    api.request("POST", "/api/v1/signals", body={"name": "SWIFT_READY", "bdate": "2026-12-03"})
    stream = api.request("GET", "/api/v1/events/stream")
    assert stream.status == 200
    types = [e["type"] for e in stream.body["events"]]
    assert "signal.emitted" in types


# ==============================================================================
# TS-05: End-to-End CTM XML Reverse-Engineering Regression
# ==============================================================================

def test_ts05_e2e_ctm_xml_to_sortflow_execution():
    ctm_xml = (FIXTURES / "eod_settlement.xml").read_text(encoding="utf-8")
    assert "EOD_SETTLEMENT" in ctm_xml
    assert sanitize_autoedit("/opt/tx/extract.sh %%ODATE") == "/opt/tx/extract.sh ${bdate}"

    migrated_yaml = migrate_ctm_xml(ctm_xml)
    spec = validate_line_yaml(migrated_yaml)
    assert spec["metadata"]["name"] == "EOD_SETTLEMENT"

    parcels_by_id = {p["id"]: p for p in spec["parcels"]}
    assert parcels_by_id["EXTRACT_TX"]["command"] == "/opt/tx/extract.sh ${bdate}"
    assert parcels_by_id["LOAD_DWH"]["wait_for_signals"] == ["EXTRACT_TX_OK"]
    assert parcels_by_id["EXTRACT_TX"]["on_success"]["emit_signals"] == ["EXTRACT_TX_OK"]
    assert parcels_by_id["LOAD_DWH"]["locks"][0]["name"] == "DWH_EXCLUSIVE"
    assert parcels_by_id["LOAD_DWH"]["locks"][0]["mode"] == "exclusive"

    engine = SortFlowMiniEngine()
    for p in spec["parcels"]:
        engine.submit(
            ParcelRun(
                run_id=f"run_{p['id']}",
                parcel_id=p["id"],
                wait_signals=p.get("wait_for_signals", []),
                emit_signals=p.get("on_success", {}).get("emit_signals", []),
                locks=[lk["name"] for lk in p.get("locks", [])],
            )
        )

    assert engine.runs["run_EXTRACT_TX"].state == "RUNNING"
    assert engine.runs["run_LOAD_DWH"].state == "WAITING_DEPS"

    engine.complete("run_EXTRACT_TX", exit_code=0)
    assert engine.runs["run_LOAD_DWH"].state == "RUNNING"
    engine.complete("run_LOAD_DWH", exit_code=0)
    assert engine.runs["run_LOAD_DWH"].state == "SUCCEEDED"
    assert "EXTRACT_TX_OK" in engine.signals


def test_ts05_migrated_yaml_matches_handwritten_reference():
    """Migrator output must be semantically equivalent to the spec's handwritten YAML."""
    ctm_xml = (FIXTURES / "eod_settlement.xml").read_text(encoding="utf-8")
    migrated = yaml.safe_load(migrate_ctm_xml(ctm_xml))

    reference = yaml.safe_load(
        """
    apiVersion: sortflow/v1
    kind: Line
    metadata:
      name: EOD_SETTLEMENT
    parcels:
      - id: EXTRACT_TX
        runner: srv-tx-01
        command: "/opt/tx/extract.sh ${bdate}"
        on_success:
          emit_signals: ["EXTRACT_TX_OK"]
      - id: LOAD_DWH
        runner: srv-dwh-01
        wait_for_signals: ["EXTRACT_TX_OK"]
        locks:
          - name: "DWH_EXCLUSIVE"
            mode: exclusive
        command: "/opt/dwh/load.sh ${bdate}"
    """
    )

    assert migrated["metadata"]["name"] == reference["metadata"]["name"]
    m_by_id = {p["id"]: p for p in migrated["parcels"]}
    r_by_id = {p["id"]: p for p in reference["parcels"]}
    for pid, ref in r_by_id.items():
        got = m_by_id[pid]
        assert got["runner"] == ref["runner"]
        assert got["command"] == ref["command"]
        assert got.get("wait_for_signals", []) == ref.get("wait_for_signals", [])
        assert got.get("on_success", {}).get("emit_signals", []) == ref.get("on_success", {}).get(
            "emit_signals", []
        )
        assert got.get("locks", []) == ref.get("locks", [])
