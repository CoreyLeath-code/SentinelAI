# Durable incident notifications

Migration 011 adds an outbox keyed by the immutable lifecycle audit ID and a durable local receipt table. A trigger creates one notification intent in the same transaction as each newly recorded opened, escalated, acknowledged or resolved event. A failed enqueue rolls back the audit and associated transition. Existing audit rows are not backfilled. Ordinary stateless drift calculations do not enqueue notifications.

The reference worker claims one due intent with a UUID token and a 30-second database lease using SKIP LOCKED. A private authenticated HTTP POST sends only the audit ID to the local receiver. The receiver commits an idempotent receipt before returning 204; the worker can settle success only while its lease is valid and the receipt exists. Failed requests retry with exponential delay of 1–256 seconds. Ten claimed attempts (including expired leases) are the budget; exhausted intents are quarantined rather than silently discarded. A crash between receipt and settlement may repeat the HTTP request, but the receipt primary key prevents duplicate durable records. Claims are not strict per-incident ordering guarantees. The local receipt and audit metadata reside in the same reference warehouse; this is not a distributed external delivery acknowledgment.

## Manual reference setup

Apply migration 011 after 010 as warehouse owner with a tested backup and stopped writers. Fresh volumes apply it automatically. Run docker/roles/incident_notifications.sql as owner, supplying distinct INCIDENT_NOTIFICATION_WORKER_PASSWORD and INCIDENT_NOTIFICATION_RECEIVER_PASSWORD securely in the psql environment. Use dedicated credentials and verified PostgreSQL TLS. The two roles can invoke only their respective delivery functions; neither can read raw audit data or directly update queue/receipt tables.

Use the existing drift service Python requirements to obtain psycopg2. Run the receiver and worker as separate restricted processes with their respective INCIDENT_NOTIFICATION_DATABASE_URL values and the same strong INCIDENT_NOTIFICATION_TOKEN (32–512 printable non-space ASCII characters). Both default to loopback port 8088. Run from the repository root:

```bash
python monitoring/incident_notifications.py receiver
```

In a separate restricted process:

```bash
python monitoring/incident_notifications.py worker
```

Set INCIDENT_NOTIFICATION_HOST and INCIDENT_NOTIFICATION_PORT only for a reviewed private deployment. The reference HTTP hop uses bearer authentication without TLS, so keep it loopback-only; require authenticated encrypted transport for any nonlocal production hop. The host is resolved to an explicit private address and redirects are not followed. Never publish this endpoint. Receiver data consists only of the numeric audit identity; an authorized receiver can record an existing ID but cannot create arbitrary audit events.

For owner-operated inspection, join outbox and receipt IDs to incident_lifecycle_audit. Delivered rows retain the timestamp; quarantined rows retain attempts. A receipt can exist without settlement if the sender crashed or exhausted its retry budget after the receiver accepted it. Investigate this ambiguous state before any manual recovery. There is no automated replay, purge or hard storage quota yet. Retention and queue monitoring are follow-up requirements; since notification intent is mandatory for new lifecycle audit rows, storage exhaustion can fail the entire incident transaction. Monitor database capacity and do not deploy this reference implementation unattended at scale. No external paging, webhook forwarding to third parties, individual human acknowledgment of receipt, automatic worker Compose/Helm deployment or production SLA is claimed.

CI exercises existing lifecycle transitions and their generated intents, actual authenticated private HTTP, a receiver database outage returning HTTP 503, expired lease fencing, retry after a persisted receipt, unique receipt counts, resolution delivery, quarantine and role separation. Lease expiry and terminal attempts are accelerated in disposable database fixtures; no live production services are changed.
