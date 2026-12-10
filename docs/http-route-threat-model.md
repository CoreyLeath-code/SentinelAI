# Reference HTTP route inventory and threat model

Scope: the checked-in Compose application stack and API/dashboard TLS overlays. Kubernetes, monitoring extensions, frontend/demo applications and live AWS are distinct deployment surfaces; this is not a complete inventory of their routes. Use the reference stack only with synthetic data until deployment-specific review.

| Listener | Route and method | Access and boundary |
|---|---|---|
| Ingestion gateway :8080 | POST /log | Service bearer token checked by Go backend; 1 MiB gateway limit, 100 requests/s per source IP (burst 200), no gateway write retry |
| Ingestion gateway :8080 | GET /health, /ready | Unauthenticated probes; gateway allows exact paths only |
| Ingestion backend :8080 | /metrics | Internal unauthenticated Prometheus scrape; not forwarded by gateway |
| Ingestion gateway :8081 | /nginx_status | Internal exporter access; no host mapping |
| Drift :7070 | POST /drift | Service bearer authentication before body/native execution; TLS gateway limit 1 MiB and 10 requests/s per source IP (burst 20) |
| Drift :7070 | GET /health, /ready, /metrics | Probes unauthenticated; metrics excluded at TLS gateway |
| Guard :8000 | POST /summarize | Service bearer authentication before body/upstream work; TLS gateway limit 128 KiB and 10 requests/s per source IP (burst 20) |
| Guard :8000 | GET /health, /metrics | Probe and metrics unauthenticated; metrics excluded at TLS gateway |
| Dashboard gateway :8501 | Streamlit HTTP and WebSocket paths | Basic auth at gateway, rate limit, authorization header stripped before proxying; backend not host-published |
| Prometheus :9090 | Monitoring UI/API | Default loopback binding, no application auth configured in base Compose |
| Grafana :3000 | Monitoring UI/API | Anonymous access and signup disabled, admin credential required; default loopback binding |

The Python service route allowlists are asserted against actual FastAPI route registration in their existing test suites. Generated Swagger, ReDoc and OpenAPI routes are disabled on both backends, including direct local access. No new application routes or authorization scopes are introduced. Go routing is defined in ingestion-service/main.go; NGINX exact path forwarding is defined in nginx/ingestion-load-balancer.conf, nginx/ingestion-tls.conf and nginx/ai-api-tls.conf. The base Compose file publishes drift/Guard directly on loopback by default, not behind their TLS gateway. Do not change loopback bindings or use local auth mode outside isolated development. The TLS overlay forces required bearer auth and removes direct drift/Guard mappings. Metrics remain trusted-network endpoints, not authenticated user APIs.

## Data flows and risks

| Flow / asset | Threat | Current controls and remaining action |
|---|---|---|
| Client -> ingestion -> PostgreSQL or configured Snowflake warehouse | Token theft, malformed input, duplicate writes, resource exhaustion | Required bearer auth, gateway limits, stable event IDs, restricted PostgreSQL roles and tested persistence; TLS overlay for ingress, separate DB TLS overlay; validate Snowflake separately |
| Client -> drift -> native CLI / optional persistence | Invalid histogram, native subprocess exhaustion | Strict validation, bounded process/body/concurrency contracts, fixed executable, sanitized errors; retain native and HTTP coverage |
| Client -> Guard -> optional Ollama / warehouse | Prompt injection, telemetry disclosure, SSRF, oversized upstream responses | Existing telemetry minimization and output redaction, bounded upstream responses and disabled redirects; review configured upstream trust and egress restrictions, do not treat summaries as trusted instructions |
| Operator -> dashboard -> internal services / warehouse | Credential theft, unauthorized reads, SSRF | Authenticated edge gateway, optional edge TLS, restricted roles and dashboard SSRF tests; verify backend isolation and service-to-service authorization |
| Prometheus/exporter -> metrics; Grafana -> Prometheus | Operational metadata exposure | Private application metrics at gateway, loopback UI defaults; restrict scraper identity/network and secure monitoring UI before external use |
| Outbox worker -> Firehose -> S3 (optional) | Excess IAM access, data retention or misdelivery | Existing local delivery and Terraform contracts; live workload identity, cloud delivery and cleanup acceptance remain open |

## Trust boundary decisions

Application bearer tokens are service-level shared credentials, not user identities or per-record authorization. Generate independent high-entropy tokens; store outside Git, rotate by provisioning new secrets and recreating affected clients/services in a coordinated maintenance window. Verify denial of retired tokens and successful use of new tokens. Rotate dashboard htpasswd and TLS material with reviewed permissions, restart/reload the gateway, verify certificate trust and negative auth. The combined reference CI rotation contract now exercises replacement bearer tokens and dashboard Basic credentials, rejects retired and cross-service credentials, verifies preserved warehouse events and repeats the dashboard mTLS peer-denial test. This disposable maintenance-window rehearsal passed in the [PR #188 combined contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824545/job/148826441320). No live rotation, zero-downtime rotation or certificate revocation proof is claimed.

TLS termination is optional at the reference edge. By default gateway-to-backend and dashboard-to-service HTTP remain plaintext. The merged [AI backend TLS overlay](ai-backend-tls.md) protects drift and Guard transport with verified server certificates. The merged [ingestion TLS overlay](ingestion-backend-tls.md) adds equivalent server authentication for ingestion, and the merged [dashboard backend TLS overlay](dashboard-backend-tls.md) verifies the reverse-proxy hop while confining cleartext to loopback. The [combined encrypted segmented profile](encrypted-segmented-profile.md) passed its integrated dashboard mTLS peer-denial contract in [PR #165](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48344513217/job/148447777333). Do not claim full application-wide mTLS. Base Compose default network permits lateral reachability; network overlays reduce reachability but require separate per-port policy validation. Prometheus and Grafana exposure, dashboard framework routes, Kubernetes/Helm paths and cloud data flows must receive deployment-specific review. No vulnerability exceptions granted. The [reference security acceptance matrix](reference-security-acceptance.md) links the merged route, authentication, TLS, least-privilege, monitoring and scan evidence. Actual environment review remains mandatory; do not interpret the scoped engineering checklist as production authorization.
