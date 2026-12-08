# Reliability and operations dashboard

The existing Grafana file provider automatically provisions **SentinelAI — Reliability & Operations** (UID sentinel-reliability-v1). It is read-only in the UI; version dashboard changes in Git. The dashboard selects the existing Prometheus datasource by name using a datasource variable, avoiding any change to existing datasource UIDs.

Start the normal monitored services and then Grafana and Prometheus with the usual Compose profiles and configured credentials. For the base local reference:

```bash
docker compose up -d prometheus grafana
```

Open http://127.0.0.1:3000/d/sentinel-reliability-v1 after authenticating with the configured administrator or authorized viewer account. In the segmented profile Grafana remains loopback-bound and Prometheus is private. Do not expose Grafana or Prometheus directly on an untrusted network; configure reviewed TLS and access controls for remote use.

## Panels and interpretation

- Four monthly SLO/budget panels show observed 30-day availability and latency ratios and remaining error budgets only when nominal scrape history meets the 95% coverage gate. Availability target is 99.9%; latency target is 95%. Negative budgets are preserved, not clamped. A missing ratio, zero eligible traffic or insufficient history is not success.
- Nominal coverage and observed eligible request volume show why a new deployment may not have monthly SLO values. Coverage is a minimum among observed instances, not evidence that every replica is being scraped.
- Fast and slow availability burn charts show 5m/1h and 30m/6h rates. The corresponding alerts also require traffic floors and both windows to breach. The charts alone are not the alert predicate.
- Request rate, p95, server-error ratio and core scrape/gateway/warehouse status support operational triage. Core scrape health is not end-user availability.
- Firing alerts, recent drift detections, shared queue capacity, dead letters/quarantine, oldest delivery age and snapshot/ledger health support incident response. Shared queue counts use max across instances rather than sum. Optional Firehose and notification queues may be unconfigured; missing series remain unknown, never forced to zero.

See [service SLOs](service-slos.md), [service monitoring](service-monitoring.md), [outbox monitoring](outbox-monitoring.md) and [incident notifications](incident-notifications.md) for interpretation and recovery. The dashboard contains 18 data panels and 29 query expressions. It uses the existing recording rules and bounded-cardinality metrics; no raw event or request IDs are used. There are no fabricated default values.

## Verification and limitations

The dedicated CI contract starts disposable Grafana and Prometheus with the reference configuration but without the core application services. It verifies file provisioning, restricted anonymous access, read-only datasource/dashboard, panel count, and execution of every panel expression through the live Grafana datasource proxy. The four deliberately unavailable core scrape targets must return 0, and monthly SLO panels must remain empty when history is absent. Existing promtool tests separately verify synthetic SLO and alert mathematics. The smoke test does not render or compare browser screenshots, demonstrate a real 30-day production history, measure service performance, or certify complete replica discovery. Operational fault acceptance, external paging and production security gates remain follow-up requirements.
