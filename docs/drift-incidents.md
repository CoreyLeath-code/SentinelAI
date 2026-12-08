# Automated drift incidents

Migration 009 adds transactional incident correlation for newly inserted, versioned contract-v2 drift events. The existing authenticated /drift API and optional persistence configuration are unchanged. Stateless requests, non-detected windows and legacy rows without version metadata do not open incidents. No historical backfill is performed.

For each detected event, the database trigger creates or updates a single unresolved model_drift incident keyed by (model_id, model_version, feature_name, baseline_version, bin_schema_version). A partial unique index and atomic upsert prevent concurrent producers from creating two open incidents for the same key. The score event ID remains globally unique. An identical retry does not insert a score and cannot increment incident counts. The drift_incident_events table retains one link per distinct detected event, with its observed severity. Baseline, score, incident and link commit or roll back together.

## Reference severity policy v1

Apply these fixed bands only if the configured statistical contract already reports detected drift:

| Severity | Rule |
| --- | --- |
| Critical | PSI >= 1.0 or KS >= 0.6 |
| High | PSI >= 0.5 or KS >= 0.3, unless critical |
| Medium | Other detected drift |

Severity reflects the maximum observed band during an open incident; later lower-severity detections do not downgrade it. These are selected reference bands, not calibrated business impact, clinical risk or measured service-level objectives. Detection thresholds still come from the native engine configuration and are persisted with each score. The latest processed event ID reflects processing order, whereas last_window_end is the greatest observed window end; late windows do not regress it. Counts represent distinct detected events, not necessarily distinct non-overlapping windows.

A non-drift window does not automatically resolve an incident. Once an incident is resolved, a new distinct detection for that key creates a new incident. Replaying a previously persisted event never opens a new incident. Migration 010 adds [operator acknowledgment, authorized resolution and lifecycle auditing](incident-lifecycle.md). Notification delivery and handling delayed pre-resolution events remain subsequent work. An owner may manage fixtures in CI; no new application write permission or public incident endpoint is added.

## Deployment

Apply migration 009 as the warehouse owner after 008, with writers stopped and a tested backup. Fresh volumes apply it automatically. The existing drift role does not receive direct incident mutation or event-link read privileges; a SECURITY DEFINER trigger with a fixed search path performs the transaction. Reprovision the reference dashboard role after migration 009 to expose safe correlation metadata; raw histogram and incident details remain restricted. The dashboard displays recent window scores and incident metadata, not an authoritative incident total (existing summary joins may show multiple rows). Do not drop the additive schema on rollback without preserving data; an older application can still insert compatible scores, and the trigger remains active for versioned detected rows.

CI exercises actual C++ computation, HTTP persistence and PostgreSQL grouping, concurrent detection and retry, severity escalation, independent baseline versions, non-drift behavior, resolved-incident reopening, event-link integrity, denied direct mutation, and forced incident-write failure rollback. No live deployment or notification delivery is claimed.
