-- Migration 013: bounded completed-delivery retention; preserve lifecycle evidence.
BEGIN;
SET LOCAL lock_timeout='5s';
ALTER TABLE public.incident_notification_recovery_audit
    DROP CONSTRAINT IF EXISTS incident_notification_recovery_audit_audit_id_fkey;
ALTER TABLE public.incident_notification_recovery_audit
    DROP CONSTRAINT IF EXISTS incident_notification_recovery_lifecycle_fk;
ALTER TABLE public.incident_notification_recovery_audit
    ADD CONSTRAINT incident_notification_recovery_lifecycle_fk
    FOREIGN KEY(audit_id) REFERENCES public.incident_lifecycle_audit(id) ON DELETE RESTRICT;
CREATE INDEX IF NOT EXISTS incident_notification_delivered_idx
    ON public.incident_notification_outbox(delivered_at,audit_id)
    WHERE delivered_at IS NOT NULL;

-- Coordinate late duplicate receipts with retention: the row lock prevents
-- a receiver from recreating a receipt after its completed intent is pruned.
CREATE OR REPLACE FUNCTION public.receive_incident_notification(target_id bigint)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    PERFORM 1 FROM public.incident_notification_outbox q
    WHERE q.audit_id=target_id FOR KEY SHARE;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO public.incident_notification_receipts(audit_id)
    VALUES(target_id) ON CONFLICT DO NOTHING;
    RETURN true;
END
$$;
REVOKE ALL ON FUNCTION public.receive_incident_notification(bigint) FROM PUBLIC;

-- Invoker rights, owner-only by default. No dynamic cutoff or batch size.
-- Preserve lifecycle and recovery audit rows; never remove incomplete intents.
CREATE OR REPLACE FUNCTION public.prune_completed_incident_notifications()
RETURNS integer LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE
    selected_ids bigint[];
    removed_receipts integer;
    removed_intents integer;
BEGIN
    SELECT array_agg(c.audit_id) INTO selected_ids
    FROM (
        SELECT q.audit_id FROM public.incident_notification_outbox q
        JOIN public.incident_notification_receipts r ON r.audit_id=q.audit_id
        WHERE q.delivered_at < now()-interval '90 days'
          AND r.received_at < now()-interval '90 days'
          AND q.quarantined_at IS NULL AND q.lease_token IS NULL
        ORDER BY q.delivered_at,q.audit_id
        FOR UPDATE OF q SKIP LOCKED LIMIT 1000
    ) c;
    IF selected_ids IS NULL THEN RETURN 0; END IF;
    DELETE FROM public.incident_notification_receipts WHERE audit_id=ANY(selected_ids);
    GET DIAGNOSTICS removed_receipts=ROW_COUNT;
    DELETE FROM public.incident_notification_outbox WHERE audit_id=ANY(selected_ids)
        AND delivered_at IS NOT NULL AND quarantined_at IS NULL AND lease_token IS NULL;
    GET DIAGNOSTICS removed_intents=ROW_COUNT;
    IF removed_intents<>cardinality(selected_ids) OR removed_receipts<>removed_intents THEN
        RAISE EXCEPTION 'notification retention count mismatch';
    END IF;
    RETURN removed_intents;
END
$$;
REVOKE ALL ON FUNCTION public.prune_completed_incident_notifications() FROM PUBLIC;
COMMIT;
