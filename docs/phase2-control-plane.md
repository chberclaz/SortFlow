# Phase 2 — Control plane skeleton

Deployable **sf-hub**, **sf-engine**, and **sf-runner** processes wired to the Phase 1
domain model (`SortFlowRestStub`, `SortFlowMiniEngine`, compiler) and the
`/api/v1` + `sortflow.runner.v1` contracts.

Board / Vault / Gate are **thin interfaces only** (`sortflow.interfaces.*`); full
SSE console, secret injection, and Gate plugins are Phase 3.

## Topology (local)

```text
sf CLI / curl  -->  sf-hub (:8080 /api/v1)
                         |
                         v
                    sf-engine (:9101 internal HTTP)
                         ^
                         | framed JSON (gRPC contract mirror) on :9100
                         |
                    sf-runner (outbound connect)
```

The Runner control channel mirrors `protos/sortflow/runner/v1/runner.proto`
(`DispatchParcelRequest` / `ParcelCompleted` / heartbeat) using length-prefixed
JSON over TCP. Real mTLS gRPC lands with the Go services.

## Run locally

Three terminals (or background jobs):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 1) Engine
sf-engine --host 127.0.0.1 --runner-port 9100 --api-port 9101

# 2) Runner
sf-runner --runner-id srv-local-01 --engine-host 127.0.0.1 --engine-port 9100

# 3) Hub
sf-hub --host 127.0.0.1 --port 8080 --engine-api-url http://127.0.0.1:9101
```

Smoke a Line deploy + inject:

```bash
curl -s -H "Authorization: Bearer dev" -H "Content-Type: application/json" \
  -d '{"format":"yaml","content":"apiVersion: sortflow/v1\nkind: Line\nmetadata:\n  name: Demo\nparcels:\n  - id: hello\n    runner: srv-local-01\n    command: \"/bin/echo hi\"\n"}' \
  http://127.0.0.1:8080/api/v1/lines

curl -s -H "Authorization: Bearer dev" -H "Content-Type: application/json" \
  -d '{"name":"hello","runner":"srv-local-01","command":"/bin/echo hi"}' \
  http://127.0.0.1:8080/api/v1/runs/inject
```

## Config (env)

| Variable | Default | Service |
| --- | --- | --- |
| `SF_HUB_HOST` / `SF_HUB_PORT` | `127.0.0.1` / `8080` | Hub |
| `SF_ENGINE_API_URL` | `http://127.0.0.1:9101` | Hub → Engine |
| `SF_ENGINE_HOST` | `127.0.0.1` | Engine / Runner |
| `SF_ENGINE_RUNNER_PORT` | `9100` | Engine ↔ Runner |
| `SF_ENGINE_API_PORT` | `9101` | Engine API |
| `SF_RUNNER_ID` | `srv-local-01` | Runner |
| `SF_TOKEN` | `dev` | Hub auth |

## Out of scope (Phase 3)

- Board SSE UI, Vault KMS backend, Gate plugins (MFT/K8s/SAP/HTTP/DB)
- PostgreSQL persistence, GitOps sync, OIDC
- Go CLI binary and production mTLS gRPC
