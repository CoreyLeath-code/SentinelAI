# Durable incident notifications

Migration 011 adds an outbox keyed by the immutable lifecycle audit ID and a durable local receipt table. A trigger creates one notification intent in the same transaction as each newly recorded opened, escalated, acknowledged or resolved event. A failed enqueue rolls back the audit and associated transition. Existing audit rows are not backfilled. Ordinary stateless drift calculations do not enqueue notifications.

The reference worker claims one due intent with a UUID token and a 30-second database lease using SKIP LOCKED. A private authenticated HTTP POST sends only the audit ID to the local receiver. The receiver commits an idempotent receipt before returning 204; the worker can settle success only while its lease is valid and the receipt exists. Failed requests retry with exponential delay of 1–256 seconds. Ten claimed attempts (including expired leases) are the budget; exhausted intents are quarantined rather than silently discarded. A crash between receipt and settlement may repeat the HTTP request, but the receipt primary key prevents duplicate durable records. Claims are not strict per-incident ordering guarantees. The local receipt and audit metadata reside in the same reference warehouse; this is not a distributed external delivery acknowledgment.

## Manual reference setup

Apply migrations 011, 012 and 013 after 010 as warehouse owner with a tested backup and stopped writers. Fresh volumes apply it automatically. Run docker/roles/incident_notifications.sql as owner, supplying distinct INCIDENT_NOTIFICATION_WORKER_PASSWORD and INCIDENT_NOTIFICATION_RECEIVER_PASSWORD securely in the psql environment. Use dedicated credentials and verified PostgreSQL TLS. The two roles can invoke only their respective delivery functions; the receiver can also read aggregate queue health. Neither can read raw audit data or directly update queue/receipt tables. Reprovision the incident operator using docker/roles/incident_operator.sql after migration 012.

Use the existing drift service Python requirements to obtain psycopg2. Run the receiver and worker as separate restricted processes with their respective INCIDENT_NOTIFICATION_DATABASE_URL values and the same strong INCIDENT_NOTIFICATION_TOKEN (32–512 printable non-space ASCII characters). Both default to loopback port 8088. Run from the repository root:

```bash
python monitoring/incident_notifications.py receiver
```

In a separate restricted process:

```bash
python monitoring/incident_notifications.py worker
```

Set INCIDENT_NOTIFICATION_HOST and INCIDENT_NOTIFICATION_PORT only for a reviewed private deployment. The reference HTTP hop uses bearer authentication without TLS, so keep it loopback-only; require authenticated encrypted transport for any nonlocal production hop. The host is resolved to an explicit private address and redirects are not followed. Never publish this endpoint. Receiver data consists only of the numeric audit identity; an authorized receiver can record an existing ID but cannot create arbitrary audit events.

For owner-operated inspection, join outbox and receipt IDs to incident_lifecycle_audit. Delivered rows retain the timestamp; quarantined rows retain attempts. A receipt can exist without settlement if the sender crashed or exhausted its retry budget after the receiver accepted it. Investigate this ambiguous state before any manual recovery. Migration 012 caps outstanding intents at 10,000 rows, including quarantined intents. Enqueue reserves one slot transactionally and settlement releases it; a full budget rejects the entire associated lifecycle transaction rather than silently losing intent. Delivered rows and audit/receipt history remain uncapped by this logical limit; migration 013 provides explicit bounded maintenance of completed delivery pairs. Disk monitoring and lifecycle audit retention policy remain necessary. Stop writers before migration; if existing pending rows exceed 10,000, drain or reconcile under reviewed procedures before retrying. Never manually change the capacity ledger in production. No external paging, webhook forwarding to third parties, individual human acknowledgment of receipt, automatic worker Compose/Helm deployment or production SLA is claimed.

CI exercises existing lifecycle transitions and their generated intents, actual authenticated private HTTP, a receiver database outage returning HTTP 503, expired lease fencing, retry after a persisted receipt, unique receipt counts, resolution delivery, quarantine and role separation. Lease expiry and terminal attempts are accelerated in disposable database fixtures; no live production services are changed.

## Queue health and authorized recovery (migration 012)

An authorized incident operator can inspect:

```sql
SELECT * FROM public.incident_notification_health();
SELECT audit_id, attempts, quarantined_at
FROM public.incident_notification_outbox WHERE quarantined_at IS NOT NULL
ORDER BY quarantined_at LIMIT 100;
```

After diagnosing the failure, call `SELECT public.recover_incident_notification(42);` with the actual quarantined audit ID. An existing receipt is reconciled as delivered; otherwise the attempt budget is reset and the row made due. Recovery is serialized, and the action, prior attempt count and authenticated operator login are audited. Worker and receiver roles cannot replay; operators cannot directly mutate queue or audit rows. Recovery does not create another lifecycle notification. The same durable receipt key prevents double storage if receipt arrival races with replay. There is no automatic replay or discard.

The private receipt server exposes aggregate Prometheus text metrics at /metrics, with no per-incident labels or raw identifiers. Snapshot failure emits only snapshot_ok=0. The seven rules are loaded in the reference Prometheus configurations and cover scrape target failure, snapshot failure, ledger inconsistency, 80% capacity, quarantine, oldest pending age >300s, and expired leases. The notification receiver is manually deployed, so scrape configuration is intentionally opt-in: add a job named incident-notifications with the actual private reachable receiver address to the deployed Prometheus config, validate configuration and reload. Do not expose the loopback receipt endpoint or disable segmentation to make it reachable; a reviewed private monitoring path is required. Rules do not assert absence of an unconfigured job. The receiver's /metrics is aggregate-only but unauthenticated; restrict to a trusted monitoring network. The rule thresholds are reference defaults, not measured SLOs.

The dedicated CI contract verifies replay, reconciliation, recovery audit, health metrics, snapshot failure and denied permissions. The capacity boundary uses a transaction-local artificial full-ledger fixture (rolled back) to verify rejection of new intent/audit; it is not a 10,000-row load test. Promtool tests firing and recovery for all seven rules with synthetic series. End-to-end notification metrics scraping in the segmented deployment remains open.

## Completed notification retention (migration 013)

Default reference retention is 90 days after **both** successful settlement and receipt. The owner-only function removes up to 1,000 completed intent/receipt pairs per invocation, ordered by settlement age and audit identity, using row locks with SKIP LOCKED. Pending, quarantined, leased, missing-receipt and recent deliveries are excluded. Both deletions commit atomically; a count mismatch rolls back the batch. The pending-capacity ledger is unchanged. Lifecycle and recovery audit records are preserved, including their original audit IDs; the recovery audit foreign key now references the lifecycle audit rather than the removable outbox row.

Export any delivery evidence required by your organization's retention or legal obligations before pruning. In a trusted warehouse-owner psql session with verified TLS and a tested backup, run:

```sql
\i docker/roles/prune_incident_notifications.sql
```

The script uses a five-second lock timeout and ten-second statement timeout. Repeat manually as needed; no scheduler is enabled. An old pruned identity is no longer accepted by the receiver (HTTP 404); the receiver's row lock prevents a late request from recreating its receipt during cleanup. The worker has no pending row to redeliver. This does not promise indefinite duplicate recognition for removed rows or regulatory compliance. The lifecycle and recovery audit tables still grow; an organization-specific audit retention/archival policy remains necessary. Normal PostgreSQL vacuum and disk capacity monitoring are required; deleting rows does not necessarily return allocated disk space to the OS.

CI seeds 1,001 old completed pairs and five protected cases, verifies prune counts of 1,000, 1 and 0, checks all original lifecycle records and the recovery audit survive, verifies no late receipt recreation, and confirms the pending budget is consistent. Workers, receivers and incident operators cannot invoke the maintenance function. Fixtures are disposable and backdated, not a measured throughput or storage benchmark.
