-- Migration 011: durable notification intent for each new lifecycle audit event.
BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE IF NOT EXISTS public.incident_notification_outbox (
    audit_id bigint PRIMARY KEY REFERENCES public.incident_lifecycle_audit(id) ON DELETE RESTRICT,
    attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 10),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    lease_until timestamptz,
    delivered_at timestamptz,
    quarantined_at timestamptz,
    CHECK ((lease_token IS NULL)=(lease_until IS NULL)),
    CHECK (delivered_at IS NULL OR quarantined_at IS NULL)
);
CREATE INDEX IF NOT EXISTS incident_notification_due_idx
    ON public.incident_notification_outbox(next_attempt_at,audit_id)
    WHERE delivered_at IS NULL AND quarantined_at IS NULL;
CREATE TABLE IF NOT EXISTS public.incident_notification_receipts (
    audit_id bigint PRIMARY KEY REFERENCES public.incident_lifecycle_audit(id) ON DELETE RESTRICT,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
REVOKE ALL ON public.incident_notification_outbox,public.incident_notification_receipts FROM PUBLIC;
CREATE OR REPLACE FUNCTION public.enqueue_incident_notification()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    INSERT INTO public.incident_notification_outbox(audit_id) VALUES(NEW.id);
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.enqueue_incident_notification() FROM PUBLIC;
DROP TRIGGER IF EXISTS enqueue_incident_notification_trigger ON public.incident_lifecycle_audit;
CREATE TRIGGER enqueue_incident_notification_trigger AFTER INSERT ON public.incident_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION public.enqueue_incident_notification();

CREATE OR REPLACE FUNCTION public.claim_incident_notification(token uuid)
RETURNS TABLE(audit_id bigint,attempts integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF token IS NULL THEN RAISE EXCEPTION 'lease token required'; END IF;
    WITH exhausted AS (
        SELECT q.audit_id FROM public.incident_notification_outbox q
        WHERE q.delivered_at IS NULL AND q.quarantined_at IS NULL AND q.attempts>=10
          AND (q.lease_until IS NULL OR q.lease_until<=now())
        ORDER BY q.audit_id FOR UPDATE SKIP LOCKED LIMIT 100
    )
    UPDATE public.incident_notification_outbox q
    SET quarantined_at=clock_timestamp(),lease_token=NULL,lease_until=NULL
    FROM exhausted e WHERE q.audit_id=e.audit_id;
    RETURN QUERY
    WITH candidate AS (
        SELECT q.audit_id FROM public.incident_notification_outbox q
        WHERE q.delivered_at IS NULL AND q.quarantined_at IS NULL AND q.attempts<10
          AND q.next_attempt_at<=now() AND (q.lease_until IS NULL OR q.lease_until<=now())
        ORDER BY q.next_attempt_at,q.audit_id FOR UPDATE SKIP LOCKED LIMIT 1
    )
    UPDATE public.incident_notification_outbox q SET attempts=q.attempts+1,
        lease_token=token,lease_until=clock_timestamp()+interval '30 seconds'
    FROM candidate c WHERE q.audit_id=c.audit_id RETURNING q.audit_id,q.attempts;
END
$$;

CREATE OR REPLACE FUNCTION public.settle_incident_notification(target_id bigint,token uuid,accepted boolean)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF accepted IS NULL OR token IS NULL THEN RETURN false; END IF;
    UPDATE public.incident_notification_outbox q SET
        delivered_at=CASE WHEN accepted THEN clock_timestamp() ELSE NULL END,
        quarantined_at=CASE WHEN NOT accepted AND q.attempts>=10 THEN clock_timestamp() ELSE NULL END,
        next_attempt_at=clock_timestamp()+make_interval(secs=>least(256,power(2,q.attempts-1))::double precision),
        lease_token=NULL,lease_until=NULL
    WHERE q.audit_id=target_id AND q.lease_token=token AND q.lease_until>clock_timestamp()
        AND q.delivered_at IS NULL AND q.quarantined_at IS NULL
        AND (NOT accepted OR EXISTS (SELECT 1 FROM public.incident_notification_receipts r WHERE r.audit_id=target_id));
    RETURN FOUND;
END
$$;

-- The local receiver records only an existing notification ID, once. The
-- receipt and canonical audit metadata share this reference database.
CREATE OR REPLACE FUNCTION public.receive_incident_notification(target_id bigint)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.incident_notification_outbox q WHERE q.audit_id=target_id) THEN
        RETURN false;
    END IF;
    INSERT INTO public.incident_notification_receipts(audit_id) VALUES(target_id) ON CONFLICT DO NOTHING;
    RETURN true;
END
$$;
REVOKE ALL ON FUNCTION public.claim_incident_notification(uuid),public.settle_incident_notification(bigint,uuid,boolean),public.receive_incident_notification(bigint) FROM PUBLIC;
COMMIT;
