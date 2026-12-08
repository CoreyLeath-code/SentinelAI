# Incident lifecycle and operator audit

Migration 010 adds acknowledgment and resolution timestamps, authenticated database actor identities, and a persistent metadata-only lifecycle audit. The dashboard remains read-only. No public mutation endpoint is introduced.

## Setup and operator workflow

Apply migration 010 after 009 as the warehouse owner, after taking a backup and stopping writers. Fresh reference volumes apply migrations automatically. Reprovision the dashboard role, then provision the dedicated incident operator role using docker/roles/incident_operator.sql with INCIDENT_OPERATOR_DB_PASSWORD supplied securely in the psql environment. Use distinct credentials, a private connection and verified PostgreSQL TLS for non-disposable deployments. Do not use an owner connection for routine incident operations.

In a trusted operator psql session, inspect the incident and its current detection count:

```sql
SELECT id, severity, detection_count, acknowledged_at, resolved_at
FROM public.incidents
WHERE type='model_drift' AND NOT resolved
ORDER BY last_detected_at DESC LIMIT 100;
```

For the selected incident (example ID 42), acknowledge:

```sql
SELECT public.acknowledge_drift_incident(42);
```

After investigating and mitigating the cause, review the current detection count and resolve explicitly (example count 3):

```sql
SELECT public.resolve_drift_incident(42, 3);
```

Resolution requires prior acknowledgment and an exact reviewed count. A newer detection processed first makes the review stale and returns stale_review; investigate and review again. Both operations lock the row, so concurrent calls cannot create duplicate transitions. Repeating acknowledgment or resolution returns already_acknowledged or already_resolved where applicable. Missing or unsupported incident IDs return not_found. Resolution without acknowledgment returns acknowledgment_required. An already resolved incident is not reopened; subsequent distinct detected events open a new incident, and late historical windows can still open incidents under the current correlation policy.

## Audit and permissions

The incident_lifecycle_audit table records opened, escalated, acknowledged and resolved transitions with incident ID, database session login, severity, detection count and timestamp. Audit writes commit with their associated state changes; failure rolls back the transition. Ordinary drift credentials cannot perform operator transitions. Operators cannot directly mutate incident rows or forge/delete audit entries, and cannot read raw baseline histograms or incident details. The dashboard displays state and timestamps without actor identities.

The audit uses database session_user, so shared credentials identify the shared login rather than an individual human. Use separately managed individual identities in a reviewed deployment. Database owners remain privileged and direct owner updates can bypass the operator functions; this is not externally tamper-proof evidence. No historical lifecycle backfill or invented timestamps are added for legacy resolved incidents. Migration 011 adds [durable local notification delivery](incident-notifications.md). No automatic resolution, external paging, audit retention scheduler or public operator API is provided.

CI exercises real PostgreSQL concurrent acknowledgment and resolution, stale reviews, new detections after resolution, audit failure rollback and permission boundaries. Native drift correlation remains covered by its own HTTP contract.
