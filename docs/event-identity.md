# Ingestion event identity and retry contract

POST /log accepts an optional event_id, a case-sensitive 1–128 character identifier composed of ASCII letters, digits, dot, underscore and hyphen. Clients should generate a globally unique stable identifier before their first request and reuse it for retries. If omitted, the service generates a random 128-bit hexadecimal identifier; retries without a client-supplied ID are not deduplicated. Every successful response includes event_id.

The database uniquely indexes event_id. The first successful insert stores a SHA-256 fingerprint of the normalized client payload. An identical retry returns 202 with the same event_id and does not insert a second row or enqueue another best-effort Firehose message. Reusing an ID for a different payload returns 409. Concurrent requests rely on the database unique index, not in-memory locks, so replicas share the same deduplication boundary.

The fingerprint excludes event_id, normalizes omitted status to ok and explicit timestamps to UTC, and is computed before assigning a server timestamp. JSON object ordering is normalized by Go marshaling; numeric representations in features (for example 1 versus 1.0) are intentionally not guaranteed equivalent. Unknown fields and invalid identifiers are rejected. The global ID namespace assumes a trusted dedicated producer environment; multi-tenant ownership and authorization are not implemented.

## Upgrade

Fresh PostgreSQL volumes automatically apply docker/initdb/02_event_identity.sql. Existing volumes do not rerun init scripts. Back up the database, stop ingestion writers, apply migration 002 as the warehouse owner, and rerun the dedicated role provisioner if that overlay is used. For the local Compose reference, with PostgreSQL running and the correct configured project:

```bash
docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/initdb/02_event_identity.sql
```

Substitute the actual configured database and owner names. Use the same Compose overlays used by the deployment. Apply the database-role overlay's provisioner after migration to grant only event_id and payload_sha256 read access plus required insert columns. Do not delete the database volume. Existing rows retain NULL event IDs, and older application binaries can still write rows without IDs; a rollback should keep the additive schema rather than drop deduplication data. New ingestion requires the migrated columns and permissions at startup. Building the unique index takes a table lock; schedule a maintenance window for large warehouses. Verify the expected unique index is present before promotion.

## Failure and validation scope

A timeout or lost response can leave a committed row; stable client IDs allow a safe retry while that row is retained. Deleting a row also deletes its deduplication history. Firehose remains a best-effort mirror with a commit-to-enqueue failure window, not an exactly-once delivery mechanism. Durable outbox/replay is a separate roadmap task.

CI adds concurrent identical requests, mismatched-payload rejection, generated IDs, restart replay, persisted row counts, and existing database-role checks. Production-scale performance and live AWS delivery remain unverified.
