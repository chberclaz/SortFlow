# Phase 3 — Ops surface

Board SSE console, Vault secret injection, Gate plugins, and GitOps Line deploy —
built on the Phase 1–2 contracts.

## Run the stack

```bash
pip install -e ".[dev]"

# Optional: seed Vault
export SF_VAULT_FILE=$PWD/fixtures/vault.example.yaml

# Terminal 1 — Engine (uses same vault file for dispatch-time injection)
SF_VAULT_FILE=$PWD/fixtures/vault.example.yaml \
  sf-engine --host 127.0.0.1 --runner-port 9100 --api-port 9101

# Terminal 2 — Runner (Gate plugins registered for gate.mft|k8s|sap|http|db)
sf-runner --runner-id srv-local-01 --engine-host 127.0.0.1 --engine-port 9100

# Terminal 3 — Hub + Board UI
SF_VAULT_FILE=$PWD/fixtures/vault.example.yaml \
  sf-hub --host 127.0.0.1 --port 8080 --engine-api-url http://127.0.0.1:9101
```

Open **http://127.0.0.1:8080/board** for the live console (SSE + quarantine actions).

## Vault

| Mechanism | How |
| --- | --- |
| File | `SF_VAULT_FILE=fixtures/vault.example.yaml` |
| Env | `SF_SECRET_<name>=value` (lowercased name) |
| API | `PUT /api/v1/vault/secrets/{name}` `{"value":"..."}` (list returns names only) |

At inject/dispatch time Hub resolves `${secret.*}` in parcel `env` before Engine/Runner see them. Values are never written to Board event payloads.

## Gates (Runner)

| `task_type` | Plugin | Stub behavior |
| --- | --- | --- |
| `gate.mft` | MFT | Fake SFTP transfer + checksum |
| `gate.k8s` | K8s | Fake Job Succeeded |
| `gate.sap` | SAP | Fake BAPI/spool id |
| `gate.http` | HTTP | Real HTTP or `stub://…` |
| `gate.db` | DB | SQL dry-run success |

List via `GET /api/v1/gates`.

## GitOps

```bash
# One-shot deploy of Line YAML under a directory
sf-gitops fixtures/lines --hub-url http://127.0.0.1:8080

# Watch mode
sf-gitops fixtures/lines --hub-url http://127.0.0.1:8080 --watch

# Or Hub webhook-style sync
curl -s -H "Authorization: Bearer dev" -H "Content-Type: application/json" \
  -d '{"root":"fixtures/lines"}' \
  http://127.0.0.1:8080/api/v1/gitops/sync
```

Each file is schema-validated (`validate_line_yaml`) then `POST /api/v1/lines`.

## Board SSE

`GET /api/v1/events/stream` emits `text/event-stream` events (`parcel.state_changed`,
`signal.emitted`, `quarantine.entered`, `gitops.deployed`, …). The Board UI
subscribes and also polls `/api/v1/board/runs` + `/api/v1/board/signals`.
