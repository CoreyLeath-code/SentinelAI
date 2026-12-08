-- Run as warehouse owner after migration 006. Use separate operator credentials.
\set ON_ERROR_STOP on
\getenv operator_password OUTBOX_OPERATOR_DB_PASSWORD
BEGIN;
SELECT pg_advisory_xact_lock(71354001);
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='sentinel_outbox_operator') THEN
        CREATE ROLE sentinel_outbox_operator NOLOGIN;
    END IF;
    IF EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='sentinel_outbox_operator')
       OR EXISTS (SELECT FROM pg_shdepend d JOIN pg_roles r ON r.oid=d.refobjid
                  WHERE r.rolname='sentinel_outbox_operator' AND d.refclassid='pg_authid'::regclass AND d.deptype='o') THEN
        RAISE EXCEPTION 'Unexpected operator role ownership or membership';
    END IF;
END $$;
ALTER ROLE sentinel_outbox_operator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
ALTER ROLE sentinel_outbox_operator SET search_path=pg_catalog,public;
SET LOCAL password_encryption='scram-sha-256';
SELECT format('ALTER ROLE sentinel_outbox_operator PASSWORD %L', :'operator_password') \gexec
REVOKE ALL ON SCHEMA public FROM sentinel_outbox_operator;
GRANT USAGE ON SCHEMA public TO sentinel_outbox_operator;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM sentinel_outbox_operator;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM sentinel_outbox_operator;
GRANT SELECT (event_id,created_at,attempts,dead_lettered_at,replay_count,last_replayed_at)
    ON public.firehose_outbox TO sentinel_outbox_operator;
GRANT EXECUTE ON FUNCTION public.replay_firehose_event(text) TO sentinel_outbox_operator;
GRANT EXECUTE ON FUNCTION public.discard_expired_firehose_event(text) TO sentinel_outbox_operator;
GRANT SELECT ON public.firehose_recovery_audit TO sentinel_outbox_operator;
COMMIT;
