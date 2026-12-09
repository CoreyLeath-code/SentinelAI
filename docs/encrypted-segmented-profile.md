# Combined encrypted and segmented reference deployment

This profile composes the existing least-privilege PostgreSQL roles, verified PostgreSQL TLS, edge API TLS, dashboard edge TLS, network segmentation, AI backend TLS, ingestion backend TLS and dashboard backend TLS overlays. Provision all credentials, certificate chains, CA files and separate leaf keys using their respective guides before starting. Use only reviewed private endpoints and synthetic data until security acceptance is complete.

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.database-roles.yml \
  -f docker-compose.postgres-tls.yml \
  -f docker-compose.api-tls.yml \
  -f docker-compose.dashboard-tls.yml \
  -f docker-compose.segmented.yml \
  -f docker-compose.ai-backend-tls.yml \
  -f docker-compose.ingestion-backend-tls.yml \
  -f docker-compose.dashboard-backend-tls.yml \
  -f docker-compose.dashboard-backend-mtls.yml up -d --build
```

The new separate hosted CI job preserves the original segmented-network gate and checks the actual combined profile. It generates disposable CA and independent server leaf keys, starts the full stack, verifies network membership and private host ports, verifies the shared dashboard namespace and loopback-only plaintext listener, tests authenticated and unauthorized API requests, checks durable event persistence, validates three restricted PostgreSQL identities using TLS, and checks all four Prometheus targets (three API HTTPS scrapes and one existing private exporter HTTP scrape).

## Scope and remaining gaps

The shared dashboard namespace exposes its HTTPS backend proxy on its network interfaces. The new combined profile appends the dedicated [dashboard mTLS overlay](dashboard-backend-mtls.md), so peers must present an authorized gateway client certificate. The combined gate checks reachable Drift and Guard network peers without client credentials are denied, and confirms edge Basic authentication remains required. Do not treat network membership as a substitute for identity. Combined mTLS acceptance remains pending fresh CI. The exporter and Grafana/Prometheus transport boundaries remain separately scoped. Drift persistence and external model/AWS delivery are disabled by the segmented reference profile. The new job is not a production, Kubernetes or cloud attestation and does not establish full mTLS, universal per-port firewall enforcement or immutable image promotion. CI results for this combined profile are pending.

## Verified previous profile

[PR #161](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48340548933/job/148433454687) passed the combined encrypted segmented contract, with 25/25 integration jobs and 5/5 benchmark jobs. [PR #162](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48342432262/job/148440277472) passed the standalone dashboard mTLS job; the integrated resilience job was still running at follow-up inspection. The new combined mTLS gate must pass before claiming integrated peer authorization.

## Credential rotation rehearsal

The combined mTLS job passed in [PR #165](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48344513217/job/148447777333). The follow-up extends that same profile with a synthetic maintenance-window rotation of three service bearer tokens and the dashboard Basic password. It replaces only the application API containers, restarts edge gateways, replaces the password file atomically, and checks retired and cross-service token denial, rejection without a new database row, successful replacement credentials, continued dashboard peer denial and preservation of the original committed event. CI for this extension is pending. This is not a zero-downtime rotation, client certificate revocation, database-password rotation or live operator acceptance. Never apply these disposable credentials to a deployment.
