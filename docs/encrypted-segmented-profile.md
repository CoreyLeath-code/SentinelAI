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
  -f docker-compose.dashboard-backend-tls.yml up -d --build
```

The new separate hosted CI job preserves the original segmented-network gate and checks the actual combined profile. It generates disposable CA and independent server leaf keys, starts the full stack, verifies network membership and private host ports, verifies the shared dashboard namespace and loopback-only plaintext listener, tests authenticated and unauthorized API requests, checks durable event persistence, validates three restricted PostgreSQL identities using TLS, and checks all four Prometheus targets (three API HTTPS scrapes and one existing private exporter HTTP scrape).

## Scope and remaining gaps

The shared dashboard namespace exposes its HTTPS backend proxy on its network interfaces. TLS server authentication does not establish client authorization; a trusted-network peer may bypass dashboard edge Basic authentication. Do not treat network membership as a substitute for identity. A subsequent client-authenticated backend or equivalent verified isolation control is needed. The exporter and Grafana/Prometheus transport boundaries remain separately scoped. Drift persistence and external model/AWS delivery are disabled by the segmented reference profile. The new job is not a production, Kubernetes or cloud attestation and does not establish full mTLS, universal per-port firewall enforcement or immutable image promotion. CI results for this combined profile are pending.
