-- Provision separately as warehouse owner after migration 008.
\set ON_ERROR_STOP on
\getenv drift_password DRIFT_DB_PASSWORD
BEGIN;
SELECT pg_advisory_xact_lock(71354001);
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='sentinel_drift') THEN
        CREATE ROLE sentinel_drift NOLOGIN;
    END IF;
    IF EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='sentinel_drift')
       OR EXISTS (SELECT FROM pg_shdepend d JOIN pg_roles r ON r.oid=d.refobjid
                  WHERE r.rolname='sentinel_drift' AND d.refclassid='pg_authid'::regclass AND d.deptype='o') THEN
        RAISE EXCEPTION 'Unexpected drift role ownership or membership';
    END IF;
END $$;
ALTER ROLE sentinel_drift LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
ALTER ROLE sentinel_drift SET search_path=pg_catalog,public;
SET LOCAL password_encryption='scram-sha-256';
SELECT format('ALTER ROLE sentinel_drift PASSWORD %L', :'drift_password') \gexec
REVOKE ALL ON SCHEMA public FROM sentinel_drift;
GRANT USAGE ON SCHEMA public TO sentinel_drift;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM sentinel_drift;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM sentinel_drift;
GRANT SELECT,INSERT ON public.drift_baseline_versions TO sentinel_drift;
GRANT INSERT (model_id,feature_name,psi,ks_stat,drift_detected,event_id,payload_sha256,model_version,baseline_version,bin_schema_version,window_start,window_end,contract_version,psi_threshold,ks_threshold)
    ON public.drift_scores TO sentinel_drift;
GRANT SELECT (event_id,payload_sha256) ON public.drift_scores TO sentinel_drift;
GRANT USAGE ON SEQUENCE public.drift_scores_id_seq TO sentinel_drift;
COMMIT;
