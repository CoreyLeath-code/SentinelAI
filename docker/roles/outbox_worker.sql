-- Run as dedicated warehouse owner, after migration 005.
\set ON_ERROR_STOP on
\getenv worker_password OUTBOX_WORKER_DB_PASSWORD
BEGIN;
SELECT pg_advisory_xact_lock(71354001);
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='sentinel_outbox_worker') THEN
        CREATE ROLE sentinel_outbox_worker NOLOGIN;
    END IF;
    IF EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='sentinel_outbox_worker')
       OR EXISTS (SELECT FROM pg_shdepend d JOIN pg_roles r ON r.oid=d.refobjid
                  WHERE r.rolname='sentinel_outbox_worker' AND d.refclassid='pg_authid'::regclass AND d.deptype='o') THEN
        RAISE EXCEPTION 'Unexpected worker role ownership or membership';
    END IF;
END $$;
ALTER ROLE sentinel_outbox_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
ALTER ROLE sentinel_outbox_worker SET search_path=pg_catalog,public;
SET LOCAL password_encryption='scram-sha-256';
SELECT format('ALTER ROLE sentinel_outbox_worker PASSWORD %L', :'worker_password') \gexec
REVOKE ALL ON SCHEMA public FROM sentinel_outbox_worker;
GRANT USAGE ON SCHEMA public TO sentinel_outbox_worker;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM sentinel_outbox_worker;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM sentinel_outbox_worker;
REVOKE ALL ON public.firehose_outbox, public.firehose_outbox_budget FROM PUBLIC;
GRANT SELECT, DELETE ON public.firehose_outbox TO sentinel_outbox_worker;
GRANT UPDATE (attempts,next_attempt_at,lease_token,lease_until,dead_lettered_at) ON public.firehose_outbox TO sentinel_outbox_worker;
GRANT SELECT (singleton,pending_count,pending_bytes), UPDATE (pending_count,pending_bytes) ON public.firehose_outbox_budget TO sentinel_outbox_worker;
COMMIT;
