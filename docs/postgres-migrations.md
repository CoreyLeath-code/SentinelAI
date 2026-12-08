# Versioned PostgreSQL migration management

The owner-operated runner records immutable migration versions, file names, SHA-256 hashes and application timestamps in the private sentinel_migrations.applied table. It uses a single database session, a transaction-scoped advisory lock and one transaction for the pending migration batch and its ledger rows. A failed migration rolls back the entire pending batch. Existing recorded migrations are not rerun; modified, renamed, missing or out-of-order history is rejected before changes are applied.

## New managed warehouse

Create an isolated PostgreSQL 16 container with an empty sentinel database and sentinel owner. Do not mount docker/initdb into the entrypoint when using the managed path. Select the target carefully, keep application writers stopped and use a reviewed checkout. From a trusted operator host:

```bash
python3 scripts/migrate_warehouse.py TARGET_CONTAINER --apply
python3 scripts/migrate_warehouse.py TARGET_CONTAINER --verify
```

Provision the separate application roles using the existing docker/roles scripts and configure verified TLS before admitting traffic. The runner uses the local database socket inside the selected container. It requires owner access; it is not an application runtime privilege. The verify command checks recorded history against the complete local migration set and rolls back its own transaction. It does not certify the live schema has not been manually altered.

## Upgrade and recovery

Take and independently verify a backup before upgrading. Quiesce writers and other schema tools. Keep applied SQL files byte-for-byte immutable; add a new contiguous numbered SQL file for each change. Migration 001 is the historical unwrapped schema; subsequent migration files must have standalone outer BEGIN; and COMMIT; lines, which the runner removes when constructing its atomic batch. Use only reviewed transactional SQL; arbitrary SQL and nontransactional DDL are not supported. The runner's lexical checks are not an SQL sandbox. The optional directory argument is intended for trusted reviewed migration sources and CI fixtures.

Apply, verify, reprovision any changed least-privilege grants and run application smoke tests before cutover. Advisory locking serializes this runner, not arbitrary administrative SQL. Lock and statement timeouts bound individual operations; the client also has a ten-minute deadline. Do not assume Helm rollback reverses a migration. Recover from a verified backup or use a reviewed forward migration after assessing compatibility and data loss.

The existing Compose bootstrap and historical deployments still execute numbered SQL directly and have no ledger. The runner deliberately refuses such nonempty untracked databases; it does not invent historical checksums or automatically baseline them. Existing warehouses need an independently reviewed schema reconciliation/adoption procedure or a planned migration into a fresh managed database. No automatic change to existing Compose or Helm startup is introduced.

## Acceptance drill

CI starts a clean managed warehouse, applies migrations 001–012, inserts a preserved telemetry record, checks pending detection, upgrades to 013, repeats the apply without changing ledger timestamps, and rejects altered or truncated history. A synthetic migration 014 first fails after creating a table and inserting a row, proving rollback of both DDL and ledger. Two concurrent attempts then apply a corrected synthetic 014 exactly once. CI verifies private ledger access and refusal of an independently initialized untracked warehouse. The synthetic migration exists only in a temporary test directory and is not shipped. Production adoption, live schema drift detection and operational migration scheduling are not established by this drill.
