-- Dedicated reference warehouse only. Run as the migration/warehouse owner.
\set ON_ERROR_STOP on
\getenv ingestion_password INGESTION_DB_PASSWORD
\getenv guard_password GUARD_DB_PASSWORD
\getenv dashboard_password DASHBOARD_DB_PASSWORD
BEGIN;
-- Serialize concurrent provisioning in this database.
SELECT pg_advisory_xact_lock(71354001);
DO $$
DECLARE
    role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['sentinel_ingestion','sentinel_guard','sentinel_dashboard'] LOOP
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', role_name);
        END IF;
        -- Refuse unexpected existing role memberships or ownership rather than
        -- silently retaining elevated privileges from a different deployment.
        IF EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member
                   WHERE r.rolname = role_name)
           OR EXISTS (SELECT FROM pg_shdepend d JOIN pg_roles r ON r.oid = d.refobjid
                      WHERE r.rolname = role_name AND d.refclassid = 'pg_authid'::regclass
                        AND d.deptype = 'o') THEN
            RAISE EXCEPTION 'Unexpected ownership or membership for %', role_name;
        END IF;
        EXECUTE format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT', role_name);
        EXECUTE format('ALTER ROLE %I SET search_path = pg_catalog, public', role_name);
    END LOOP;
END $$;
SET LOCAL password_encryption = 'scram-sha-256';
SELECT format('ALTER ROLE sentinel_ingestion PASSWORD %L', :'ingestion_password') \gexec
SELECT format('ALTER ROLE sentinel_guard PASSWORD %L', :'guard_password') \gexec
SELECT format('ALTER ROLE sentinel_dashboard PASSWORD %L', :'dashboard_password') \gexec
-- Dedicated warehouse: public schema is not writable by arbitrary logins.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM sentinel_ingestion, sentinel_guard, sentinel_dashboard;
GRANT USAGE ON SCHEMA public TO sentinel_ingestion, sentinel_guard, sentinel_dashboard;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM sentinel_ingestion, sentinel_guard, sentinel_dashboard;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM sentinel_ingestion, sentinel_guard, sentinel_dashboard;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;
GRANT INSERT (model_id, model_version, latency_ms, tokens_in, tokens_out, status, features, created_at, event_id, payload_sha256)
    ON public.inference_logs TO sentinel_ingestion;
GRANT SELECT (event_id, payload_sha256) ON public.inference_logs TO sentinel_ingestion;
GRANT USAGE ON SEQUENCE public.inference_logs_id_seq TO sentinel_ingestion;
GRANT INSERT (event_id, payload) ON public.firehose_outbox TO sentinel_ingestion;
GRANT EXECUTE ON FUNCTION public.firehose_outbox_health() TO sentinel_ingestion;
GRANT SELECT (singleton, pending_count, pending_bytes), UPDATE (pending_count, pending_bytes)
    ON public.firehose_outbox_budget TO sentinel_ingestion;
GRANT INSERT (incident_id, summary, model_used) ON public.incident_summaries TO sentinel_guard;
GRANT USAGE ON SEQUENCE public.incident_summaries_id_seq TO sentinel_guard;
GRANT SELECT (id, model_id, model_version, latency_ms, tokens_in, tokens_out, status, created_at)
    ON public.inference_logs TO sentinel_dashboard;
GRANT SELECT (model_id, feature_name, psi, ks_stat, drift_detected, computed_at,
              model_version, baseline_version, window_start, window_end)
    ON public.drift_scores TO sentinel_dashboard;
GRANT SELECT (id, type, severity, resolved, created_at, model_id, model_version, feature_name, baseline_version, bin_schema_version, detection_count, last_window_end, last_detected_at, acknowledged_at, resolved_at) ON public.incidents TO sentinel_dashboard;
GRANT SELECT (incident_id, summary) ON public.incident_summaries TO sentinel_dashboard;
ALTER ROLE sentinel_dashboard SET default_transaction_read_only = on;
COMMIT;
