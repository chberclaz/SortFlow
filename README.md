# SortFlow

Jobs-as-Code workload orchestration platform — a modern successor to BMC Control-M.

| Phase | Status |
| --- | --- |
| 1 — Verification core | Merged (compiler, mini-engine, CTM tools, TS-01–TS-05) |
| 2 — Control plane | Merged (`sf-hub` / `sf-engine` / `sf-runner`) |
| 3 — Ops surface | Board SSE, Vault, Gates, GitOps |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## Run Hub + Engine + Runner + Board

```bash
export SF_VAULT_FILE=$PWD/fixtures/vault.example.yaml

sf-engine --host 127.0.0.1 --runner-port 9100 --api-port 9101
sf-runner --runner-id srv-local-01 --engine-host 127.0.0.1 --engine-port 9100
sf-hub --host 127.0.0.1 --port 8080 --engine-api-url http://127.0.0.1:9101
```

- Board UI: http://127.0.0.1:8080/board
- GitOps: `sf-gitops fixtures/lines --hub-url http://127.0.0.1:8080`

Full ops runbook: [`docs/phase3-ops-surface.md`](docs/phase3-ops-surface.md).  
Control-plane notes: [`docs/phase2-control-plane.md`](docs/phase2-control-plane.md).

## Layout

```text
sortflow/
  compiler.py engine.py cli.py api.py migrator.py   # Phase 1
  services/{hub,engine,runner}/                     # Phase 2
  board/         # SSE console UI
  vault/         # Secret store + ${secret.*} injection
  gates/         # MFT / K8s / SAP / HTTP / DB plugins
  gitops/        # Line YAML deploy from a directory
protos/ docs/ fixtures/ tests/
```

## CLI

| Command | Purpose |
| --- | --- |
| `sf-validate` / `sf-translate` / `sf-migrate` | Phase 1 offline tools |
| `sf-hub` / `sf-engine` / `sf-runner` | Control plane |
| `sf-gitops` | Deploy Line YAML from a Git/working tree |

## Verification

`pytest` covers TS-01–TS-05, Phase 2 smoke, and Phase 3 Vault/Gates/Board/GitOps tests.
