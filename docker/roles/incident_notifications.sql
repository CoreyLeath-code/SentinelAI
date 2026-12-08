-- Dedicated notification roles, provision as owner after migration 012.
\set ON_ERROR_STOP on
\getenv worker_password INCIDENT_NOTIFICATION_WORKER_PASSWORD
\getenv receiver_password INCIDENT_NOTIFICATION_RECEIVER_PASSWORD
BEGIN;
SELECT pg_advisory_xact_lock(71354001);
DO $$
DECLARE role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['sentinel_notification_worker','sentinel_notification_receiver'] LOOP
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname=role_name) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN',role_name);
        END IF;
        IF EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=role_name)
           OR EXISTS (SELECT FROM pg_shdepend d JOIN pg_roles r ON r.oid=d.refobjid
                      WHERE r.rolname=role_name AND d.refclassid='pg_authid'::regclass AND d.deptype='o') THEN
            RAISE EXCEPTION 'Unexpected notification role ownership or membership';
        END IF;
        EXECUTE format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT',role_name);
        EXECUTE format('ALTER ROLE %I SET search_path=pg_catalog,public',role_name);
    END LOOP;
END $$;
SET LOCAL password_encryption='scram-sha-256';
SELECT format('ALTER ROLE sentinel_notification_worker PASSWORD %L', :'worker_password') \gexec
SELECT format('ALTER ROLE sentinel_notification_receiver PASSWORD %L', :'receiver_password') \gexec
REVOKE ALL ON SCHEMA public FROM sentinel_notification_worker,sentinel_notification_receiver;
GRANT USAGE ON SCHEMA public TO sentinel_notification_worker,sentinel_notification_receiver;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM sentinel_notification_worker,sentinel_notification_receiver;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM sentinel_notification_worker,sentinel_notification_receiver;
REVOKE ALL ON FUNCTION public.claim_incident_notification(uuid),public.settle_incident_notification(bigint,uuid,boolean),public.receive_incident_notification(bigint)
    FROM sentinel_notification_worker,sentinel_notification_receiver;
GRANT EXECUTE ON FUNCTION public.claim_incident_notification(uuid),public.settle_incident_notification(bigint,uuid,boolean) TO sentinel_notification_worker;
GRANT EXECUTE ON FUNCTION public.receive_incident_notification(bigint) TO sentinel_notification_receiver;
GRANT EXECUTE ON FUNCTION public.incident_notification_health() TO sentinel_notification_receiver;
COMMIT;
