# Operational incident recovery drill

The disposable CI job **End-to-end operational incident and recovery drill** starts a fresh PostgreSQL warehouse with migrations and the separate drift, incident operator, notification worker and receiver roles. It compiles the native C++ engine, serves its real HTTP API on loopback using Uvicorn, and starts the actual durable receipt server on a separate loopback port. It never targets a live deployment.

## Acceptance sequence

1. Submit a synthetic medium drift observation over HTTP. Verify that one incident and one durable notification intent are persisted; resolution before acknowledgment is rejected.
2. Make the receipt server's database connection unavailable while the warehouse stays healthy. Verify one failed delivery attempt, a retained pending intent, no receipt, and a failed snapshot metric. Restore the receiver connection and wait for the worker's natural retry (no forced lease or retry timestamp changes).
3. Acknowledge with the restricted operator role, deliver the acknowledgment, submit a critical drift event and retry it unchanged. Confirm the same incident escalates exactly once and stale resolution is rejected.
4. Stop the disposable PostgreSQL container. Verify a new drift request returns HTTP 503, the receipt metrics expose a failed snapshot without stale values, and the worker cannot claim work.
5. Restart PostgreSQL, confirm the rejected event did not persist, retry it with its original event ID, review the updated detection count, and resolve with the restricted operator role.
6. Verify exactly three unique persisted drift events linked to one resolved incident, four distinct durable lifecycle receipts (opened, acknowledged, escalated, resolved), zero pending notifications and a consistent budget ledger.

The job emits diagnosis and recovery messages plus an observed elapsed time from the database stop command to resolved incident delivery. This is a single synthetic run, not a production RTO or latency benchmark. The existing Prometheus rule and Alertmanager firing/retry/recovery contracts remain separate; this drill exercises the per-incident durable notification path and its actual health endpoint, not external paging or a human acknowledgment of receipt.

## Operator escalation and recovery

If a drift notification appears, inspect the versioned baseline and detection count before acknowledging. Verify the severity and any newer detections before resolution. On a failed notification snapshot, investigate receiver database connectivity; do not treat missing metrics as zero backlog. On a warehouse outage, check PostgreSQL readiness, authentication and required migrations; do not bypass durable persistence. Retry rejected submissions using their original event IDs. For quarantined work, inspect the receipt and use the authorized recovery procedure. Confirm the notification ledger, pending work and incident state before closing the operational review.

See [incident lifecycle](incident-lifecycle.md), [incident notifications](incident-notifications.md), [service monitoring](service-monitoring.md), [SLOs](service-slos.md) and [dashboard](reliability-dashboard.md). Do not execute the destructive container-stop drill against a production or shared warehouse. CI uses disposable loopback credentials and removes its test volumes in cleanup. Database TLS and secure network separation are covered by other CI contracts; this isolated drill does not replace them.
