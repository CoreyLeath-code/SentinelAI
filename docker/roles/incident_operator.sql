-- Provision as warehouse owner after migration 012, with a distinct operator password.
\set ON_ERROR_STOP on
\getenv operator_password INCIDENT_OPERATOR_DB_PASSWORD
BEGIN;
SELECT pg_advisory_xact_lock(71354001);
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='sentinel_incident_operator') THEN
        CREATE ROLE sentinel_incident_operator NOLOGIN;
    END IF;
    IF EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='sentinel_incident_operator')
       OR EXISTS (SELECT FROM pg_shdepend d JOIN pg_roles r ON r.oid=d.refobjid
                  WHERE r.rolname='sentinel_incident_operator' AND d.refclassid='pg_authid'::regclass AND d.deptype='o') THEN
        RAISE EXCEPTION 'Unexpected incident operator role ownership or membership';
    END IF;
END $$;
ALTER ROLE sentinel_incident_operator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
ALTER ROLE sentinel_incident_operator SET search_path=pg_catalog,public;
SET LOCAL password_encryption='scram-sha-256';
SELECT format('ALTER ROLE sentinel_incident_operator PASSWORD %L', :'operator_password') \gexec
REVOKE ALL ON SCHEMA public FROM sentinel_incident_operator;
GRANT USAGE ON SCHEMA public TO sentinel_incident_operator;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM sentinel_incident_operator;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM sentinel_incident_operator;
GRANT SELECT (id,type,severity,resolved,created_at,model_id,model_version,feature_name,baseline_version,bin_schema_version,detection_count,last_window_end,last_detected_at,acknowledged_at,acknowledged_by,resolved_at,resolved_by)
    ON public.incidents TO sentinel_incident_operator;
GRANT SELECT ON public.incident_lifecycle_audit TO sentinel_incident_operator;
GRANT EXECUTE ON FUNCTION public.acknowledge_drift_incident(bigint),public.resolve_drift_incident(bigint,bigint) TO sentinel_incident_operator;
GRANT SELECT (audit_id,attempts,next_attempt_at,lease_until,delivered_at,quarantined_at)
    ON public.incident_notification_outbox TO sentinel_incident_operator;
GRANT SELECT ON public.incident_notification_recovery_audit TO sentinel_incident_operator;
GRANT EXECUTE ON FUNCTION public.recover_incident_notification(bigint),public.incident_notification_health() TO sentinel_incident_operator;
COMMIT;
