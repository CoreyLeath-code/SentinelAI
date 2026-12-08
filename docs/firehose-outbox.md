# Transactional Firehose outbox — durable delivery

The optional FIREHOSE_OUTBOX_CAPTURE=true mode atomically persists primary inference records and NDJSON delivery payloads. It is disabled by default and mutually exclusive with FIREHOSE_ENABLED=true (the legacy in-memory mirror). The isolated segmented reference profile forces capture off. The delivery worker is a separate process using the same ingestion binary, and should be deployed only in a reviewed staging environment until remaining release gates are verified.

## Migration and worker setup

Back up existing databases, stop writers and workers, apply migrations 002, 003, 004, 005, 006 and 007 in order as the warehouse owner, and rerun the application role provisioner where applicable. Fresh volumes automatically apply the init scripts. Migration 004 adds expiring lease tokens, retry scheduling and an attempt counter. Migration 005 adds durable dead-letter state and explicit operator replay. Reprovision the worker role after migration 005. Preserve the additive schema and queue when rolling back; do not delete the volume.

Provision the separate sentinel_outbox_worker role as the database owner using docker/roles/outbox_worker.sql. Supply a strong unique OUTBOX_WORKER_DB_PASSWORD through the environment of psql (not on its command line). For an already configured Compose deployment, provision using a trusted admin session:

```bash
docker compose exec -T -e OUTBOX_WORKER_DB_PASSWORD postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/outbox_worker.sql
```

The environment variable must already be securely set; substitute actual owner/database names and use the same Compose overlays. Grant the worker no primary table access, use a distinct worker DSN with verified TLS in staging, and supply reviewed AWS workload credentials with only the required Firehose PutRecordBatch permission. The worker command is `./sentinel-ingestion outbox-worker`; set OUTBOX_WORKER_DATABASE_URL, FIREHOSE_DELIVERY_STREAM and AWS_REGION in its environment. No automatic worker deployment is added in this change. Start a separately managed worker process/container with appropriate network access, credentials and termination grace period. Do not expose database ports publicly or place credentials in source control.

## Delivery semantics

Workers atomically claim up to 100 eligible records using SELECT FOR UPDATE SKIP LOCKED, bounded to 3 MiB of raw record payloads per batch. Every claimed record carries the batch's random 60-second lease token. They call PutRecordBatch outside the database transaction, with a five-second request context. Acknowledgment deletes only the row matching the current unexpired lease and decrements its capacity ledger in the same transaction. Crashes or ambiguous responses can trigger redelivery after lease expiry. Failed delivery schedules exponential retry from one to 256 seconds; delivery is limited to ten claimed attempts per replay cycle. Delivery is at least once under eventual recovery and available capacity, not exactly once. Firehose acknowledgment is not proof of downstream S3 delivery. Consumers must deduplicate by event_id. Multiple destinations per outbox are not supported; keep the same configured stream until the queue drains.

Capacity is limited to 10,000 rows or 256 MiB logical payload, and each payload to 1,024,000 bytes. Capacity exhaustion returns 503 and rolls back a new primary insert. Oversized mirror records return 422. Identical committed retries do not enqueue again, and old events are not backfilled. These limits are not physical disk/WAL limits. Raw telemetry is stored until acknowledged; use restrictive roles and review retention. The worker may read queue payloads but not primary telemetry; it has update/delete privileges on the queue and budget and must be trusted. Dead letters retain their existing capacity reservation; persistent failures can still fill the queue. No automatic deletion policy exists. Monitoring and retention automation remain outstanding. Do not manually alter queue rows without reconciling the ledger.

CI tests actual PostgreSQL concurrent leasing, stale lease rejection, retry/recovery, fake publish results, atomic capacity reclamation and primary row survival. No live AWS calls or production deployment are performed.

## Batch response and failure contract

The worker validates the response count, FailedPutCount and individual record acknowledgments. Only confirmed successes are removed from the outbox; explicit failures are rescheduled. A request error, missing response, inconsistent count or ambiguous acknowledgment causes all members to be retried. The response order is matched to the exact request order, not the database ordering. Settlement is individually transactional with a shared ten-second deadline; any unresolved record remains recoverable after lease expiry. Aggregate settlement counts are logged without record contents. A successful Firehose publish followed by failed database acknowledgment can cause duplicates. The configured bounds are not measured throughput. CI exercises byte-bounded claims, duplicate-lease prevention, mixed responses, ambiguous responses and exact capacity accounting using fake publishers, not live AWS.

## Dead letters and operator replay

After ten claimed attempts, unconfirmed records are quarantined in the existing durable outbox with dead_lettered_at set. Expired final-attempt leases are also quarantined; claims that ended in a crash consume an attempt. Workers skip quarantined rows. The original payload, event ID and capacity reservation are preserved; no records are silently purged, and the 10,000-record/256 MiB combined budget still applies. Dead letters may contain records already accepted by Firehose when acknowledgment was ambiguous. Review the destination and resolve the failure before replay. Downstream deduplication remains necessary.

Provision a distinct operator using docker/roles/outbox_operator.sql as the warehouse owner with a securely supplied OUTBOX_OPERATOR_DB_PASSWORD. The operator can inspect queue metadata but cannot read raw payloads, delete records, or directly update queue state. The narrowly scoped replay function is not executable by PUBLIC or the delivery worker. Inspect dead letters in a trusted operator SQL session:

```sql
SELECT event_id, attempts, dead_lettered_at, replay_count, last_replayed_at
FROM public.firehose_outbox WHERE dead_lettered_at IS NOT NULL
ORDER BY dead_lettered_at LIMIT 100;
```

Use the ingestion binary with the distinct verified-TLS OUTBOX_OPERATOR_DATABASE_URL set securely:

```bash
./sentinel-ingestion outbox-replay EVENT_ID
```

This resets the chosen quarantined record's attempts and makes it eligible for delivery immediately; it increments replay_count and records last_replayed_at while the row exists. Repeating replay for an active or missing ID fails. Replay does not itself publish, increase capacity, or create a second primary event. There is no bulk replay or automatic payload purge. Queue metadata is removed on successful delivery, but migration 006 preserves recovery transitions in a separate audit table. Restrict access, monitor dead letters and capacity, and define a reviewed retention/export policy before live use. CI uses a disposable database and fake publisher, testing final failure, crash quarantine, role isolation, replay and capacity recovery.

## Retention and recovery history

Migration 006 adds a separate metadata-only recovery audit. Quarantine, replay, recovered-row settlement and discard are recorded transactionally with the original event ID, database login, timestamp, attempt and replay counts. It survives outbox row deletion and does not contain raw telemetry. Application roles cannot directly insert, update or delete audit entries. The operator can read the audit. The audit records database transitions, not independent proof of AWS delivery; database owners and trusted worker credentials remain privileged, so this is not a tamper-proof external audit system. Historical transitions before migration 006 are not reconstructed.

Reprovision the operator role after migration 006. Review and export any required evidence before discarding an unrecoverable dead letter. Only a dead letter quarantined for at least 30 days, with no active lease, can be discarded. Set the distinct operator DSN securely and explicitly confirm a single event:

```bash
./sentinel-ingestion outbox-discard EVENT_ID --confirm
```

This irreversibly removes the queued mirror payload, records the discard, and releases its capacity in one transaction. It does not delete the primary inference event. A discarded event will not be automatically recaptured by a repeated ingestion request with the same ID. No automatic discard is scheduled. The 30-day minimum is a reference policy, not a compliance determination. Review your organization's obligations before enabling or using it.

For audit metadata, an optional owner-only maintenance script at docker/roles/prune_outbox_audit.sql removes at most 1,000 rows older than 180 days per invocation. Export required history before running it, review the retention policy, and use the same database/Compose project as the deployment. No automatic scheduler or physical disk cap is installed. Recovery history is persistent but not necessarily retained forever. The script cannot delete outbox payloads or inference records. CI verifies age gating, authorization, ledger rollback, recovery audit survival and bounded audit pruning in a disposable database.

Migration 007 adds aggregate-only outbox monitoring; reprovision ingestion roles after applying it. See [monitoring and alert response](outbox-monitoring.md). External notification delivery remains a separate task.
