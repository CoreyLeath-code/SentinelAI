# Verified ingestion backend TLS — optional reference profile

Apply this overlay after the [AI backend TLS overlay](ai-backend-tls.md). The Go ingestion service uses a TLS-only listener when INGESTION_TLS_MODE=required. Missing, incomplete or unreadable server credentials fail startup; default HTTP remains available only when all three TLS settings are unset. The NGINX gateway verifies the backend CA and the DNS identity ingestion-service. The dashboard health client and Prometheus verify the same identity. The in-container tls-ready command probes its own loopback listener using the internal CA and explicit server identity, rather than a different replica selected by service DNS.

Provision nginx/backend-tls/ingestion/tls.crt and tls.key with DNS:ingestion-service in the leaf SAN, using the existing internal CA at nginx/backend-tls/ca/ca.crt. The key must be readable by GID 10001 (0640, restricted write permissions). Use a distinct key from drift and Guard. Scaled reference ingestion replicas share the service certificate; per-replica identity and mTLS are not implemented. Keep the signing key outside mounted directories.

```bash
docker compose -f docker-compose.yml -f docker-compose.api-tls.yml -f docker-compose.ai-backend-tls.yml -f docker-compose.ingestion-backend-tls.yml up -d --build
```

Apply the optional database, dashboard, and segmentation overlays before the backend TLS overlays when combining profiles. The new combined API backend contract does not test the full segmented profile. Only the three application backend HTTP ports are encrypted; Streamlit backend, exporter and monitoring UI transports remain separate tasks. No live Kubernetes/cloud changes are made. Rotate certificates using the procedure in the AI backend TLS guide; recreate affected services and verify all clients before retiring old trust.

The new CI contract exercises authenticated ingestion, verified local readiness, gateway denial for incorrect backend hostname, rejection of untrusted certificates and plaintext, private metrics and successful HTTPS Prometheus scrapes alongside the existing AI backend tests. Unit tests check configuration failure, certificate loading, probe identity, redirect refusal and TLS bind failure. Results are pending; do not infer production readiness or claim a successful run before CI completes.

## Verified reference acceptance

[PR #159](https://github.com/CoreyLeath-code/SentinelAI/pull/159) merged after ten successful workflows, 23 integration jobs and five benchmark jobs. The [ingestion backend contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48329961677/job/148395391599) passed. Codex reported no findings; CodeRabbit identified a configured-port readiness issue, corrected in the follow-up by sharing the listener port default and adding regression coverage. The [dashboard backend overlay](dashboard-backend-tls.md) is the next transport milestone.
