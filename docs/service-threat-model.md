# SentinelAI service threat model — Phase 2 working document

Scope: reference Docker Compose services; not a production authorization or an exhaustive audit of other API, backend, frontend, GPU, Kubernetes or Helm paths. Treat telemetry, model output and all network requests as untrusted.

| Boundary | Assets and threats | Control / remaining gap |
|---|---|---|
| Ingestion gateway /log | Unauthorized telemetry, flooding, duplicates | Per-service bearer token, body and gateway rate limits; idempotency and distributed abuse protection pending |
| Go /health, /ready, /metrics | Operational reconnaissance | Public gateway only forwards health/readiness; scrape internal service; private network policy pending |
| Drift POST /drift | Unauthorized computation, oversized vectors, process exhaustion | Independent bearer token, bounded JSON and subprocess concurrency, validated histogram contract |
| Drift /health, /ready, /metrics | Operational metadata leakage | Local/trusted network only; deployment isolation pending |
| Guard POST /summarize | Unauthorized inference, prompt injection, sensitive logs, resource exhaustion | Separate bearer token, bounded request and concurrency, no upstream redirects, advisory output; content redaction, upstream response bounds and privacy review pending |
| Guard /health, /metrics | Operational metadata leakage | Local/trusted network only; deployment isolation pending |
| Streamlit dashboard | Unauthorized database reads and displayed telemetry | Authenticated NGINX gateway with loopback default and opt-in TLS; no direct dashboard host port; read-only SQL session and sanitized query errors; individual identity provider and least-privilege database role pending |
| Grafana / Prometheus | Metrics exposure, administrator access | Local binding, configured Grafana password; production access and isolation pending |
| Warehouse / Firehose / S3 | Data disclosure, loss, tampering | Private AWS bucket design; database role separation, TLS, retention, outbox and live verification pending |

## Deployment rules

- Use independent randomly generated service credentials, injected through environment-specific secret management; never put credentials in source, logs or telemetry. Rotate each independently by updating its service and authorized callers.
- Never use local auth mode outside an isolated synthetic-data development environment.
- Do not publish service/metrics/database ports on untrusted interfaces. Dashboard HTTPS overlay is provided; production still requires verified TLS termination for the remaining APIs, network policies, operator identity lifecycle and least-privilege DB roles. The dashboard gateway is separated from the backend network; the application network remains a shared trust boundary. Four application containers use non-root users, read-only filesystems, dropped capabilities and resource limits; third-party services are not covered by these application settings.
- Shared service tokens authenticate a service capability, not an individual identity, tenant or fine-grained RBAC. Multi-tenant authorization is not implemented.
- Never execute actions based on LLM summaries. Prompt injection remains possible; review output and avoid sending sensitive logs to unapproved model endpoints.
- Review dependency and container scans, credential rotation, exception handling and incident response before release. PR image scans report findings and SBOMs. Tag-triggered release candidate scans enforce a zero HIGH/CRITICAL finding policy with no implicit exceptions. Missing or malformed reports fail validation. Exact published-image promotion, the remaining digest/action pins and review of findings remain mandatory.

Evidence for completed controls belongs in the production roadmap after merged PRs and passing tests. This document records gaps explicitly rather than declaring them remediated.

## Reference API TLS overlay

The optional [API HTTPS overlay](api-tls.md) forces required bearer auth, exposes only allowlisted API/health paths over TLS 1.2/1.3 and removes direct drift/guard host port mappings. Internal gateway-to-service and database transport remains plaintext on a trusted network; production trust boundaries, DB TLS and monitoring access require separate verification.

The optional [PostgreSQL TLS overlay](postgres-tls.md) layers verified TLS and SCRAM-only TCP access over the dedicated warehouse roles. Container-local socket administration remains trusted; Docker access, CA rotation and production rollout require separate controls.

The optional [segmented deployment overlay](network-segmentation.md) separates per-service warehouse networks and application/monitoring planes, removes public Prometheus access, and disables Firehose in the isolated reference profile. Multi-homed gateway, dashboard and monitoring workloads remain trusted; internal HTTP and per-port network policies remain outstanding.

The [Guard privacy contract](guard-privacy.md) minimizes outgoing telemetry to fixed signal labels, rejects redirects and malformed/oversized responses, and sanitizes persistence errors. Model output filtering is best-effort; trusted upstream configuration, hard deadlines, real-model evaluation and production privacy review remain separate controls.
