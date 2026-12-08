# Versioned drift persistence

Migration 008 adds immutable baseline versions keyed by model ID, model version, feature name and baseline version, and extends existing drift_scores with optional event identity, baseline reference, observation window and statistical contract metadata. Existing historical rows and stateless requests remain valid. No backfill is performed.

The opt-in mode uses the existing authenticated POST /drift route. Trusted producers explicitly register the baseline on first use; later requests with that baseline identity must supply the same expected histogram and bin schema version, otherwise the service returns 409. Histogram weights are stored as supplied, not normalized. The statistical engine still normalizes them for scoring. Producers are responsible for consistent bin definitions and window aggregation; the API does not derive bins from individual inference logs. The baseline version is immutable to the dedicated service role; a new baseline uses a new version.

Example request body:

```json
{
  "model_id": "example-model",
  "feature_name": "latency",
  "expected": [1, 2],
  "actual": [2, 1],
  "persistence": {
    "event_id": "example-window-001",
    "model_version": "v1",
    "baseline_version": "b1",
    "bin_schema_version": "bins1",
    "window_start": "2026-01-01T00:00:00Z",
    "window_end": "2026-01-01T01:00:00Z"
  }
}
```

Windows are timezone-aware, positive and at most 31 days. The producer supplies a globally unique stable event ID. Identical retries do not insert extra scores; a conflicting event ID returns 409. The request fingerprint includes the statistical contract and thresholds, so retries after threshold changes can conflict. Use explicit model and feature identifiers; the legacy defaults are still supported. A new score and any new baseline commit together. A database failure returns 503 rather than claiming persistence; retry with the same ID. Persistent responses include persisted_event_id. The legacy stateless response does not include this field. A detected-drift counter increments for new persisted events only, or each successful stateless calculation.

Fresh PostgreSQL volumes apply migration 008 automatically. For existing volumes, back up and stop writers, apply missing migrations in order as owner, and provision the separate drift role using docker/roles/drift.sql with DRIFT_DB_PASSWORD securely set in the psql environment. Use a dedicated database and distinct credentials; the role has baseline select/insert and score insert plus identity lookup only, not baseline update/delete or raw inference reads. Configure DRIFT_PERSISTENCE_ENABLED=true and DRIFT_DATABASE_URL with the dedicated DSN. The base Compose profile accepts these variables; the segmented reference profile explicitly disables persistence. A reviewed TLS/network overlay and dedicated credential provisioning for that profile remain Phase 5 work. Use verified TLS and private network access in non-disposable environments. Do not expose credentials or use a warehouse owner DSN in the drift service. Stateless computation remains available without a database; /ready still checks the native engine, not persistence availability.

The existing four native execution slots bound concurrent persistence operations too. Each DB connection has a three-second connect timeout and server-side statement/lock budgets of three/two seconds; these are per-operation limits, not a measured total end-to-end deadline. Scores store thresholds and window metadata but not actual histograms. Migration 009 adds [automatic incident correlation](drift-incidents.md) for persisted detected drift. No automatic baseline promotion, operator lifecycle, alert delivery, retention policy, tenant isolation or full historical replay is implemented in this stage. The PostgreSQL CI test uses a disposable database and actual native binary; production deployments and live workload performance are not validated.
