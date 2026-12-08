-- Migration 006: durable recovery audit and explicit age-gated discard.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE IF NOT EXISTS public.firehose_recovery_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id text NOT NULL,
    action text NOT NULL CHECK (action IN ('quarantined','replayed','recovered','discarded')),
    actor text NOT NULL,
    attempts integer NOT NULL,
    replay_count bigint NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS firehose_recovery_audit_event_idx ON public.firehose_recovery_audit (event_id,id);
CREATE INDEX IF NOT EXISTS firehose_recovery_audit_age_idx ON public.firehose_recovery_audit (recorded_at,id);
REVOKE ALL ON public.firehose_recovery_audit FROM PUBLIC;

-- No payload, credentials or error details are copied into the audit trail.
-- SECURITY DEFINER allows the transition and its audit row to commit together
-- while application roles have no direct audit write privileges.
CREATE OR REPLACE FUNCTION public.audit_firehose_recovery()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $$
DECLARE
    transition text;
BEGIN
    IF TG_OP='UPDATE' THEN
        IF OLD.dead_lettered_at IS NULL AND NEW.dead_lettered_at IS NOT NULL THEN
            transition := 'quarantined';
        ELSIF OLD.dead_lettered_at IS NOT NULL AND NEW.dead_lettered_at IS NULL THEN
            transition := 'replayed';
        ELSE
            RETURN NEW;
        END IF;
        INSERT INTO public.firehose_recovery_audit(event_id,action,actor,attempts,replay_count)
        VALUES (NEW.event_id,transition,session_user,NEW.attempts,NEW.replay_count);
        RETURN NEW;
    END IF;
    IF OLD.dead_lettered_at IS NOT NULL THEN
        transition := 'discarded';
    ELSIF OLD.replay_count > 0 THEN
        transition := 'recovered';
    ELSE
        RETURN OLD;
    END IF;
    INSERT INTO public.firehose_recovery_audit(event_id,action,actor,attempts,replay_count)
    VALUES (OLD.event_id,transition,session_user,OLD.attempts,OLD.replay_count);
    RETURN OLD;
END
$$;
REVOKE ALL ON FUNCTION public.audit_firehose_recovery() FROM PUBLIC;
DROP TRIGGER IF EXISTS firehose_recovery_audit_trigger ON public.firehose_outbox;
CREATE TRIGGER firehose_recovery_audit_trigger AFTER UPDATE OR DELETE ON public.firehose_outbox
FOR EACH ROW EXECUTE FUNCTION public.audit_firehose_recovery();

-- Explicit operator action only; a dead letter must have aged at least 30 days.
-- Deletion, audit and budget release are atomic. Never delete primary telemetry.
CREATE OR REPLACE FUNCTION public.discard_expired_firehose_event(target_event_id text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $$
DECLARE
    payload_bytes bigint;
BEGIN
    DELETE FROM public.firehose_outbox
      WHERE event_id=target_event_id AND dead_lettered_at <= now()-interval '30 days'
        AND lease_token IS NULL AND lease_until IS NULL
      RETURNING octet_length(payload) INTO payload_bytes;
    IF NOT FOUND THEN RETURN false; END IF;
    UPDATE public.firehose_outbox_budget
       SET pending_count=pending_count-1,pending_bytes=pending_bytes-payload_bytes
     WHERE singleton AND pending_count>0 AND pending_bytes>=payload_bytes;
    IF NOT FOUND THEN RAISE EXCEPTION 'outbox capacity ledger inconsistent'; END IF;
    RETURN true;
END
$$;
REVOKE ALL ON FUNCTION public.discard_expired_firehose_event(text) FROM PUBLIC;
COMMIT;
