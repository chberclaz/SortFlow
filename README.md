# SortFlow

Jobs-as-Code workload orchestration platform — a modern successor to BMC Control-M.

**Phase 1:** verification-backed reference core (YAML compiler, mini-engine, CTM→`sf` translator, REST/gRPC stubs, migrator).

**Phase 2 (this tree):** deployable **sf-hub** / **sf-engine** / **sf-runner** skeletons wired to that core. Board / Vault / Gates remain thin interfaces until Phase 3.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## Run the control plane locally

```bash
# Terminal 1 — Engine (scheduling + Runner channel + Hub API)
sf-engine --host 127.0.0.1 --runner-port 9100 --api-port 9101

# Terminal 2 — Runner (outbound connect to Engine)
sf-runner --runner-id srv-local-01 --engine-host 127.0.0.1 --engine-port 9100

# Terminal 3 — Hub (/api/v1 front door)
sf-hub --host 127.0.0.1 --port 8080 --engine-api-url http://127.0.0.1:9101
```

Details and curl examples: [`docs/phase2-control-plane.md`](docs/phase2-control-plane.md).

## Layout

```text
sortflow/
  compiler.py / engine.py / cli.py / api.py / migrator.py   # Phase 1 core
  config.py                                                # Shared service env config
  interfaces/                                              # Thin Board / Vault / Gate
  services/
    hub/                                                   # sf-hub
    engine/                                                # sf-engine
    runner/                                                # sf-runner
    protocol.py                                            # Runner control framing
protos/sortflow/runner/v1/runner.proto                     # gRPC contract
docs/                                                      # Shim map + Phase 2 runbook
tests/                                                     # TS-01…TS-05 + Phase 2 smoke
fixtures/                                                  # CTM XML samples
```

## CLI entry points

| Command | Purpose |
| --- | --- |
| `sf-validate` / `sf-translate` / `sf-migrate` | Phase 1 offline tools |
| `sf-hub` | Hub REST `/api/v1` |
| `sf-engine` | Engine scheduling + Runner control |
| `sf-runner` | Outbound execution daemon |

## Verification gate

`pytest` must stay green for **TS-01–TS-05** plus Phase 2 service smoke tests.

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

Phase 2 control-plane skeleton. Not a production HA deployment — no Postgres, OIDC, Board UI, Vault backend, or Gate plugins yet (Phase 3).
