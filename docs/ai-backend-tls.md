# Verified AI backend HTTPS — optional reference profile

This overlay encrypts and authenticates the **drift and Guard server endpoints** between the API gateway and Python services, and updates direct dashboard health checks and Prometheus scrapes to use verified HTTPS. It is opt-in, not mutual TLS; bearer tokens still authorize operation requests. Ingestion, dashboard-gateway-to-Streamlit, database and other transport boundaries are not changed by this overlay.

Provision a dedicated internal server CA and two separate leaf certificates before starting Compose. The leaf SANs must include DNS:drift-engine and DNS:llm-guard respectively. Supply the full certificate chain where required.

| Path | Content |
|---|---|
| nginx/backend-tls/ca/ca.crt | Trusted public CA certificate or chain |
| nginx/backend-tls/drift/tls.crt | Drift server certificate chain |
| nginx/backend-tls/drift/tls.key | Drift private key |
| nginx/backend-tls/guard/tls.crt | Guard server certificate chain |
| nginx/backend-tls/guard/tls.key | Guard private key |

Keep the CA signing key outside all mounted directories. Set each private key to mode 0640, readable by container GID 10001, with restricted write access. The CA directory must contain only public trust material. All backend TLS material is excluded from Git. Do not share private keys between backends. Edge certificates remain separate and follow the API TLS guide.

From the repository root, after configuring the edge TLS overlay and required bearer tokens:

```bash
docker compose -f docker-compose.yml -f docker-compose.api-tls.yml -f docker-compose.ai-backend-tls.yml up -d --build
```

The base development profile remains unchanged. Backend TLS is not a substitute for the database-role, database-TLS, dashboard-TLS and segmented-network overlays. If using those overlays, append this backend TLS file last; the combined deployment has not yet been validated by the new CI contract. NGINX verifies certificate chains and the fixed backend DNS identities; health probes, dashboard and Prometheus trust the dedicated backend CA. No plaintext fallback is configured. The TLS profile replaces the dashboard requests CA bundle with the internal CA; do not use it to make arbitrary external requests.

Rotate backend certificates and CA trust in a coordinated maintenance window: stage trust for the new CA before changing leaf certificates, recreate affected containers, verify health, authorized API calls and Prometheus targets, then retire old trust. Never disable certificate verification to recover from a failed rotation.

The disposable CI job generates separate keys and certificates, tests HTTPS health, operation authorization, direct dashboard trust and plaintext rejection, monitoring health, and wrong-hostname rejection at the gateway. The script runs in an isolated hosted runner with synthetic credentials. Pending CI results are not evidence of completed transport acceptance. Live cloud and Kubernetes TLS, mutual client authentication and ingestion/dashboard backend encryption remain open.

## Verified reference acceptance

[PR #158](https://github.com/CoreyLeath-code/SentinelAI/pull/158) merged after ten successful workflows, 22 integration jobs and five benchmark jobs. The [backend TLS contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48324426969/job/148375532666) verified HTTPS monitoring and wrong-hostname denial. An initial unrelated HTTP recovery benchmark failed at 34.50 events/s and p95 207.84 ms; its [rerun](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48324427124/job/148378458776) passed at 39.95 events/s and 5.85 ms without changing the gate. The cause of the initial spike is unconfirmed. Codex reported no findings; CodeRabbit was rate-limited. The follow-up [ingestion backend overlay](ingestion-backend-tls.md) extends transport protection to the third API service, pending new CI.
