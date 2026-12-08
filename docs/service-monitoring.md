# Service health and operation alerting

Reference Prometheus configurations now load service.rules.yml in addition to the existing outbox and incident notification rules. The new fixed-route HTTP metrics include authentication rejection and server failures. They are separate from the older business counters and native computation/summary timers, which remain available. Ingestion instruments /log (all methods); drift and guard instrument POST /drift and POST /summarize. Histograms measure service-side elapsed operation time including authentication and body handling. Counters use only HTTP response code labels, never user identifiers, model names, paths supplied by callers or payload contents. Python histograms explicitly span 5ms to 60s; ingestion uses Go's standard buckets up to 10s. The ingestion readiness gauge runs the same bounded warehouse dependency query used by readiness, without checking the optional mirror; its 3s query deadline is within the default scrape timeout. Scraping is private in the reference secure profile.

## Reference rules

| Signal | Trigger | Hold |
|---|---|---|
| Configured core metrics target down | up=0 | 1m |
| Ingestion gateway unreachable by exporter | nginx_up=0 | 1m |
| Ingestion warehouse readiness | sentinel_ingestion_warehouse_ready=0 | 1m |
| Operation 5xx ratio | >5%, at least ~20 eligible requests over 5m | 2m |
| Operation p95 latency | ingestion >0.5s, drift >2s, guard >10s; at least ~20 observed requests over 5m | 2m |
| Drift detection | recent 5m counter increase >0 | 1m |

The four recording rules aggregate by configured job across scraped instances, using rate over five minutes. Error ratio includes 2xx and 5xx responses only (client errors and redirects excluded); latency includes all observed fixed-route responses. Histograms estimate quantiles, and the sample minimum is a rate-based estimate, not an exact count. A zero/absent eligible traffic denominator must not be interpreted as healthy availability. Prometheus scrape reachability is not end-user availability; gateway exporter reachability is not a complete request-path probe. The default static service target does not guarantee scraping every replica; production discovery must enumerate all replicas to make these aggregates meaningful. Guard's successful advisory fallback is not a server error and its summary persistence is best effort. Drift alert recovery means no recent counter increase, not closure of a database incident. The drift API includes both stateless and new persisted detected events in this counter. No thresholds are claimed as measured or negotiated SLOs.

## Operator triage

For a failed scrape, inspect the private target status, service logs and network path; do not expose metrics publicly. For gateway alerts, verify exporter and NGINX reachability. For warehouse readiness, verify PostgreSQL health, TLS, role grants and required migrations before restoring traffic. For errors, inspect status counts and dependency failures without logging raw payloads. For latency, compare the histogram and rate with resource saturation and downstream response times. For drift, inspect versioned scores, baseline provenance and open incident metadata before acknowledging or resolving; a rate alert alone is not evidence of production model degradation. Refer to the incident lifecycle and alert delivery runbooks for notification and operator actions.

CI validates synthetic firing and recovery for all six rules, low traffic suppression for error ratios, and per-service latency limits. Existing Go and Python security contract tests now verify HTTP counters for unauthorized requests and invalid authentication configuration. The real disposable ingestion resilience drill checks the readiness metric before database outage, during outage and after recovery. The local Alertmanager drill remains separate and uses the existing synthetic outbox alert. No new external paging or actual deployment is performed. Reference [service-level objectives and error-budget windows](service-slos.md) build on these metrics. End-user probes, full replica discovery and operational acceptance remain follow-up work.
