# SortFlow

Jobs-as-Code workload orchestration platform — a modern successor to BMC Control-M.

**Phase 1 (this tree):** verification-backed reference core in Python — Line YAML compiler, in-memory Engine, CTM→`sf` CLI translator, REST/gRPC contract stubs, and CTM XML migrator. Deployable Hub / Engine / Runner services and the Go CLI land in later phases; package layout leaves room for them.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## Layout

```text
sortflow/          # Phase 1 reference library
  compiler.py      # Line YAML schema + DAG cycle + AutoEdit %% rejection (TS-01)
  engine.py        # Mini-engine: signals, locks, retries, quarantine, bypass (TS-03)
  cli.py           # CTM → sf translator + sf_* shim map (TS-02)
  api.py           # REST /api/v1 + gRPC contract stubs (TS-04)
  migrator.py      # CTM XML → SortFlow YAML (TS-05)
protos/            # sortflow.runner.v1 protobuf contract (for future Go services)
docs/              # sf_* shim mapping and notes
tests/             # TS-01 … TS-05 verification suite
fixtures/          # Sample CTM XML (EOD_SETTLEMENT)
```

## CLI entry points (Phase 1)

| Command | Module | Purpose |
| --- | --- | --- |
| `sf-validate` | `sortflow.compiler` | Validate Line YAML offline |
| `sf-translate` | `sortflow.cli` | Translate a CTM utility line to `sf` |
| `sf-migrate` | `sortflow.migrator` | Convert CTM DEFTABLE XML → SortFlow YAML |

## Verification gate

All changes must keep `pytest` green for **TS-01** through **TS-05** (`tests/test_sortflow_suite.py`).

## Terminology (CTM → SortFlow)

| CTM | SortFlow |
| --- | --- |
| EM / Server / Agent | Hub / Engine / Runner |
| Folder / Job | Line / Parcel |
| Condition | Signal |
| Control / Quantitative | Lock / Quota |
| AutoEdit `%%` | `${var.*}` / `${bdate}` |
| Error queue | Quarantine |

## Status

Phase 1 reference core only. Do not expect a deployable Hub/Engine/Runner from this tree yet.
