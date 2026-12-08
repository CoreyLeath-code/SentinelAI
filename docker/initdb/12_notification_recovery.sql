-- Migration 012: bound outstanding intent count; audit controlled recovery.
BEGIN;
SET LOCAL lock_timeout='5s';
LOCK TABLE public.incident_lifecycle_audit IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.incident_notification_outbox IN SHARE ROW EXCLUSIVE MODE;
CREATE TABLE IF NOT EXISTS public.incident_notification_budget (
    singleton boolean PRIMARY KEY CHECK(singleton),
    pending_count bigint NOT NULL CHECK(pending_count BETWEEN 0 AND 10000)
);
INSERT INTO public.incident_notification_budget(singleton,pending_count)
SELECT true,count(*) FROM public.incident_notification_outbox WHERE delivered_at IS NULL
ON CONFLICT(singleton) DO NOTHING;
CREATE INDEX IF NOT EXISTS incident_notification_pending_idx
    ON public.incident_notification_outbox(audit_id) WHERE delivered_at IS NULL;
CREATE TABLE IF NOT EXISTS public.incident_notification_recovery_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    audit_id bigint NOT NULL REFERENCES public.incident_notification_outbox(audit_id) ON DELETE RESTRICT,
    action text NOT NULL CHECK(action IN ('replayed','reconciled')),
    actor text NOT NULL,
    previous_attempts integer NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS incident_notification_recovery_idx
    ON public.incident_notification_recovery_audit(audit_id,id);
REVOKE ALL ON public.incident_notification_budget,public.incident_notification_recovery_audit FROM PUBLIC;

-- Account for every inserted intent (including owner inserts) and successful
-- settlement. Quarantine keeps its reservation; replay needs no new slot.
CREATE OR REPLACE FUNCTION public.account_incident_notification()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        IF NEW.delivered_at IS NULL THEN
            UPDATE public.incident_notification_budget SET pending_count=pending_count+1
            WHERE singleton AND pending_count<10000;
            IF NOT FOUND THEN RAISE EXCEPTION 'notification queue capacity exhausted'; END IF;
        END IF;
    ELSIF OLD.delivered_at IS NULL AND NEW.delivered_at IS NOT NULL THEN
        UPDATE public.incident_notification_budget SET pending_count=pending_count-1
        WHERE singleton AND pending_count>0;
        IF NOT FOUND THEN RAISE EXCEPTION 'notification budget inconsistent'; END IF;
    ELSIF OLD.delivered_at IS NOT NULL AND NEW.delivered_at IS NULL THEN
        RAISE EXCEPTION 'delivered notification cannot become pending';
    END IF;
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.account_incident_notification() FROM PUBLIC;
DROP TRIGGER IF EXISTS account_incident_notification_trigger ON public.incident_notification_outbox;
CREATE TRIGGER account_incident_notification_trigger AFTER INSERT OR UPDATE OF delivered_at ON public.incident_notification_outbox
FOR EACH ROW EXECUTE FUNCTION public.account_incident_notification();

-- Serialized on the queue row. Existing durable receipt is evidence of local
-- acceptance: reconcile rather than emitting an unnecessary replay.
CREATE OR REPLACE FUNCTION public.recover_incident_notification(target_id bigint)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    item public.incident_notification_outbox%ROWTYPE;
    outcome text;
BEGIN
    SELECT * INTO item FROM public.incident_notification_outbox WHERE audit_id=target_id FOR UPDATE;
    IF NOT FOUND THEN RETURN 'not_found'; END IF;
    IF item.delivered_at IS NOT NULL THEN RETURN 'already_delivered'; END IF;
    IF item.quarantined_at IS NULL OR item.lease_token IS NOT NULL THEN RETURN 'not_quarantined'; END IF;
    IF EXISTS (SELECT 1 FROM public.incident_notification_receipts WHERE audit_id=target_id) THEN
        UPDATE public.incident_notification_outbox SET delivered_at=clock_timestamp(),quarantined_at=NULL
        WHERE audit_id=target_id;
        outcome := 'reconciled';
    ELSE
        UPDATE public.incident_notification_outbox SET attempts=0,next_attempt_at=clock_timestamp(),quarantined_at=NULL
        WHERE audit_id=target_id;
        outcome := 'replayed';
    END IF;
    INSERT INTO public.incident_notification_recovery_audit(audit_id,action,actor,previous_attempts)
    VALUES(target_id,outcome,session_user,item.attempts);
    RETURN outcome;
END
$$;
REVOKE ALL ON FUNCTION public.recover_incident_notification(bigint) FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.incident_notification_health()
RETURNS TABLE(pending bigint,quarantined bigint,retrying bigint,expired_leases bigint,
              oldest_pending_seconds double precision,capacity bigint,ledger_consistent boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT q.pending,q.quarantined,q.retrying,q.expired,q.oldest,10000::bigint,b.pending_count=q.pending
    FROM public.incident_notification_budget b
    CROSS JOIN (
        SELECT count(*) AS pending,
            count(*) FILTER(WHERE o.quarantined_at IS NOT NULL) AS quarantined,
            count(*) FILTER(WHERE o.quarantined_at IS NULL AND o.attempts>0 AND o.lease_token IS NULL) AS retrying,
            count(*) FILTER(WHERE o.lease_until<=now()) AS expired,
            coalesce(greatest(0,extract(epoch FROM now()-min(a.recorded_at))),0)::double precision AS oldest
        FROM public.incident_notification_outbox o
        JOIN public.incident_lifecycle_audit a ON a.id=o.audit_id
        WHERE o.delivered_at IS NULL
    ) q WHERE b.singleton;
$$;
REVOKE ALL ON FUNCTION public.incident_notification_health() FROM PUBLIC;
COMMIT;
