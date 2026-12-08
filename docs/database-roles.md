# Dedicated warehouse roles (local Compose)

Use the optional database-role overlay for a dedicated SentinelAI PostgreSQL database. It provisions separate login roles transactionally before starting applications. It does not delete or reinitialize the data volume. Back up existing data and stop existing application writers before migration. Do not run this script on a shared database: it revokes PUBLIC table, sequence and schema-create grants in public. Existing unexpected role ownership or memberships cause provisioning to fail. Use fresh reserved role names on a dedicated cluster; pre-existing custom column ACLs and other schemas are not audited by this script.

Generate three distinct secrets with openssl rand -hex 32 and put them in the ignored .env file as INGESTION_DB_PASSWORD, GUARD_DB_PASSWORD and DASHBOARD_DB_PASSWORD. Keep the existing POSTGRES_PASSWORD and DATABASE_URL configured for base Compose interpolation; the overlay replaces application DATABASE_URL values with restricted service identities. Never use the administrator DSN in production application configuration.

```bash
docker compose -f docker-compose.yml -f docker-compose.database-roles.yml up -d --build
```

| Role | Allowed |
|---|---|
| sentinel_ingestion | Insert specified telemetry columns; use its ID sequence |
| sentinel_guard | Insert incident summaries; use its ID sequence |
| sentinel_dashboard | Select only dashboard columns from four tables; default read-only transactions |

No application role owns the schema or has superuser, role creation, database creation, replication, RLS bypass or inherited role memberships. Dashboard cannot read raw feature or incident detail columns. The CI contract exercises real PostgreSQL permissions and repeated provisioning. Future migrations must explicitly grant new columns or tables as needed.

For rotation, stop affected applications, change the corresponding secret in .env, run the provisioner again with the overlay, then recreate affected services. Verify readiness and application behavior. Do not run down --volumes on an existing warehouse. The overlay is for a trusted local Docker network and uses sslmode=disable; database TLS, secret manager integration, broader network segmentation and production deployment verification remain outstanding. Base Compose without the overlay retains legacy shared credentials for compatibility; it is not the least-privilege configuration.

For encrypted database transport, apply the [PostgreSQL TLS overlay](postgres-tls.md) after this overlay. The base database-role configuration still uses plaintext on the trusted development network.

For migration 002 and later, the ingestion role also receives narrow SELECT access to event_id and payload_sha256 to verify retry identity; it still cannot read raw telemetry. Apply the [event identity migration](event-identity.md) before reprovisioning roles on an existing volume.

Migration 003 adds narrow outbox INSERT and budget SELECT/UPDATE grants. Apply [outbox migration](firehose-outbox.md) before rerunning this provisioner on an existing database. Ingestion still cannot read outbox payloads or delete queue records.
