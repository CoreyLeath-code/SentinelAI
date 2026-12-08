# Transactional Firehose outbox — capture stage

The optional FIREHOSE_OUTBOX_CAPTURE=true mode writes the primary inference event and its serialized NDJSON delivery record in the same PostgreSQL transaction. Default is false. Do not enable this mode with FIREHOSE_ENABLED=true: the legacy memory mirror and durable capture are mutually exclusive. This stage does not send records to AWS. The subsequent delivery worker will claim, publish, retry and retire pending records. Use capture only in a controlled staging environment until that worker is available.

Migration 003 creates a durable outbox with a unique event ID referencing the primary event, plus a singleton capacity ledger. The ledger atomically reserves capacity across replicas; at most 10,000 pending records or 256 MiB of serialized payload are admitted. These are logical payload limits, not physical PostgreSQL disk or WAL limits. Each payload must be at most 1,024,000 bytes. Capacity exhaustion returns HTTP 503 and rolls back the primary insert rather than acknowledging a record without its requested outbox copy. Oversized mirror payloads return 422. Identical retries of committed events do not reserve a second slot. Existing events accepted before capture was enabled are not backfilled. A committed event remains queued across process restarts.

Fresh databases apply migration 003 automatically. On existing volumes, back up, stop ingestion writers, apply migration 002 if needed, then apply migration 003 as the warehouse owner. For the local Compose reference:

```bash
docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/initdb/03_firehose_outbox.sql
```

Use the actual database and owner, and the same Compose project/overlays. Rerun the dedicated role provisioner after migrations. Its ingestion role can insert capture rows and read/update the budget but cannot read outbox payloads or delete rows. Keep the capture flag off during rollback; preserve the additive schema and pending records. The segmented reference overlay forces capture off.

A future delivery worker must atomically reclaim capacity on successful delivery, lease work across replicas, retry partial failures, manage retention/dead letters and make downstream at-least-once semantics explicit. This capture-only stage will eventually fill if not drained; do not enable it in a live production environment. Do not manually delete or modify queue rows without a reconciled ledger and reviewed recovery procedure. Raw telemetry is stored in the outbox; restrict DB access, use the TLS overlay and review data retention/privacy.

CI uses disposable PostgreSQL data and verifies atomic capture, concurrent duplicate suppression, restart persistence, payload identity, capacity exhaustion rollback and recovery, and ledger consistency. No live AWS delivery is exercised.
