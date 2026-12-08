# PostgreSQL logical backup and recovery

The reference warehouse supports a custom-format logical PostgreSQL backup with a SHA-256 integrity check and a transactional restore into a fresh isolated PostgreSQL 16 database. These operator commands use the dedicated container's local socket as the warehouse owner (sentinel database and role). They are not a general-purpose managed PostgreSQL or continuous WAL/PITR solution.

## Backup

On a trusted operator host with Docker access, choose the correct source container and a new directory on protected storage. Quiesce ingestion and delivery workers for a controlled recovery point when possible.

```bash
bash scripts/backup_warehouse.sh SOURCE_CONTAINER /protected/backup-2026-12-08
```

The directory must not already exist. It contains warehouse.dump, warehouse.sha256 and source. The script checks that the custom archive is readable and writes its SHA-256 digest; a failed backup removes incomplete files. Restrictive directory and file permissions are not encryption. Use encrypted storage, authenticated offsite copies, access controls, independent integrity protection and a reviewed retention policy. Never commit or upload actual warehouse backups to ordinary CI artifacts. A checksum detects accidental corruption, not malicious replacement of both archive and checksum.

## Restore

Provision a separate isolated PostgreSQL 16 container, initialized with an empty sentinel database and sentinel owner. Do not mount the migrations into the fresh target: the archive already includes the schema. Stop all producers and delivery workers on the recovery target. Create the nine application role names as NOLOGIN placeholders: sentinel_ingestion, sentinel_guard, sentinel_dashboard, sentinel_drift, sentinel_outbox_worker, sentinel_outbox_operator, sentinel_incident_operator, sentinel_notification_worker, sentinel_notification_receiver. The archive preserves ACLs, including PUBLIC revocations; global roles/passwords are not included. Use the existing role provisioning scripts with newly generated passwords after restoration, verify restrictive privileges, and configure database TLS separately.

```bash
bash scripts/restore_warehouse.sh NEW_TARGET_CONTAINER /protected/backup-2026-12-08 --confirm-empty
```

The restore refuses the original container name, a mismatched checksum and a nonempty public schema. Operators must independently verify that the target is truly separate (container names alone are not identity guarantees). Restore is transactional and exits on errors, without --clean or destructive overwrite. Inspect the restored tables, sequences, constraints, role permissions, incident lifecycle receipts and both queue ledgers before any traffic is admitted. Check pending, quarantined and expired leases; reconcile with external delivery acknowledgments before enabling workers. Restoring an older backup can replay externally delivered notifications or Firehose records. Never run old and recovered writers concurrently. Review the recovery point, explicitly approve the cutover and retain the original database until acceptance.

## CI evidence and limits

The isolated drill uses two PostgreSQL containers with networking disabled and the existing numbered schema migrations. It seeds primary telemetry, queued and quarantined Firehose work, a versioned drift incident, acknowledgment and durable notification intent/receipt, advisory summary and budget ledgers. It compares deterministic per-table row counts and hashes at the quiescent backup snapshot against the restored warehouse, rejects a corrupted archive and a nonempty restore, checks ACLs before reprovisioning roles, then verifies new sequence-backed events, incident escalation/resolution, durable notification settlement and ledger consistency. It deliberately writes one event after backup to demonstrate the recovery point boundary. Expected results are zero lost snapshot rows and one post-backup commit absent from the restored database.

CI records backup and restore elapsed seconds separately; those are operation durations for synthetic data, not production RTO/RPO. Provisioning, role rotation, external reconciliation, cutover and traffic verification require additional time. Scheduling, encrypted remote retention, PITR, migration checksum tracking and disaster recovery at production scale remain separate work.
