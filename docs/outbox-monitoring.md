# Outbox monitoring and alert response

Migration 007 exposes a SECURITY DEFINER aggregate-only function, firehose_outbox_health(), to the ingestion role. Reprovision the application roles after migration. The function returns counts, logical bytes, age of oldest active record and ledger consistency in a single database snapshot; no event IDs, payloads, credentials or per-model labels are exported.

When FIREHOSE_OUTBOX_CAPTURE=true, ingestion polls every 15 seconds with a two-second query context. Scrapes read the in-memory snapshot, not the database. Failed polls or snapshots older than 45 seconds expose snapshot_ok=0 and omit measurements rather than report false zero values. Disabled capture exposes capture_enabled=0 only. The existing internal /metrics route exposes these gauges; the gateway denies /metrics. The reference Prometheus config loads outbox.rules.yml. Use max across replica gauge series for a single shared warehouse, never sum; deploy separate monitoring groups for independent warehouses. The collector does not monitor a queue if capture is disabled, even if undelivered rows remain; keep monitored capture active or use a separate reviewed monitoring setup when draining.

| Signal | Reference alert | Response |
| --- | --- | --- |
| Snapshot missing | 1 minute | Check database availability, migration 007, permissions and poll duration. |
| Ledger mismatch | 1 minute | Stop affected writes/workers; investigate transaction integrity and reconcile with owner-reviewed procedure. |
| Record or byte utilization >=80% | 2 minutes | Inspect dead letters, delivery throughput and destination availability. |
| Dead letters >0 | 1 minute | Review authorized metadata; resolve destination failures before replay/discard. |
| Oldest active record >300 seconds | 2 minutes | Check worker process, AWS credentials, stream and connectivity. |
| Retrying records >0 | 5 minutes | Inspect sanitized worker logs and upstream availability. |
| Expired leases >0 | 2 minutes | Inspect worker shutdown/crash history and DB health. |

These are reference thresholds, not measured SLOs. Prometheus alerts are evaluated locally; external notification delivery and worker-specific liveness/counters are not included yet. If an ingestion scrape target disappears, use the usual Prometheus up/target monitoring (not supplied by these outbox-specific rules). Queue snapshots measure persisted state, not AWS/S3 acknowledgment. No production deployment, billing or live AWS traffic is performed by CI.

CI verifies real restricted-role aggregate scrapes, non-public metrics route, database outage behavior, no stale data, collector cardinality, Prometheus config and synthetic alert firing/recovery. The Kubernetes/Helm monitoring configuration is a separate Phase 5 reconciliation task.
