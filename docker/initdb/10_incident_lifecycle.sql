-- Migration 010: controlled acknowledgment and resolution, with durable audit.
BEGIN;
SET LOCAL lock_timeout='5s';
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS acknowledged_at timestamptz;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS acknowledged_by text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS resolved_at timestamptz;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS resolved_by text;

CREATE TABLE IF NOT EXISTS public.incident_lifecycle_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id bigint NOT NULL REFERENCES public.incidents(id) ON DELETE RESTRICT,
    action text NOT NULL CHECK (action IN ('opened','escalated','acknowledged','resolved')),
    actor text NOT NULL,
    severity text NOT NULL,
    detection_count bigint NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS incident_lifecycle_audit_incident_idx ON public.incident_lifecycle_audit(incident_id,id);
REVOKE ALL ON public.incident_lifecycle_audit FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.audit_incident_detection()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $$
DECLARE transition text;
BEGIN
    IF NEW.type IS DISTINCT FROM 'model_drift' THEN RETURN NEW; END IF;
    IF TG_OP='INSERT' THEN
        transition := 'opened';
    ELSIF OLD.severity IS DISTINCT FROM NEW.severity AND NOT NEW.resolved THEN
        transition := 'escalated';
    ELSE
        RETURN NEW;
    END IF;
    INSERT INTO public.incident_lifecycle_audit(incident_id,action,actor,severity,detection_count)
    VALUES(NEW.id,transition,session_user,NEW.severity,NEW.detection_count);
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.audit_incident_detection() FROM PUBLIC;
DROP TRIGGER IF EXISTS audit_incident_detection_trigger ON public.incidents;
CREATE TRIGGER audit_incident_detection_trigger AFTER INSERT OR UPDATE ON public.incidents
FOR EACH ROW EXECUTE FUNCTION public.audit_incident_detection();

-- Lock the incident so simultaneous operator calls cannot duplicate transitions.
-- Only the database-authenticated login is recorded, never a caller-supplied actor.
CREATE OR REPLACE FUNCTION public.acknowledge_drift_incident(target_id bigint)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $$
DECLARE current_row public.incidents%ROWTYPE;
BEGIN
    SELECT * INTO current_row FROM public.incidents
    WHERE id=target_id AND type='model_drift' FOR UPDATE;
    IF NOT FOUND THEN RETURN 'not_found'; END IF;
    IF current_row.resolved THEN RETURN 'already_resolved'; END IF;
    IF current_row.acknowledged_at IS NOT NULL THEN RETURN 'already_acknowledged'; END IF;
    UPDATE public.incidents SET acknowledged_at=clock_timestamp(),acknowledged_by=session_user WHERE id=target_id;
    INSERT INTO public.incident_lifecycle_audit(incident_id,action,actor,severity,detection_count)
    VALUES(target_id,'acknowledged',session_user,current_row.severity,current_row.detection_count);
    RETURN 'acknowledged';
END
$$;

-- An operator must supply the detection count they reviewed. A new detection
-- arriving first makes this review stale; no state or audit changes are made.
CREATE OR REPLACE FUNCTION public.resolve_drift_incident(target_id bigint, reviewed_count bigint)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $$
DECLARE current_row public.incidents%ROWTYPE;
BEGIN
    SELECT * INTO current_row FROM public.incidents
    WHERE id=target_id AND type='model_drift' FOR UPDATE;
    IF NOT FOUND THEN RETURN 'not_found'; END IF;
    IF current_row.resolved THEN RETURN 'already_resolved'; END IF;
    IF current_row.acknowledged_at IS NULL THEN RETURN 'acknowledgment_required'; END IF;
    IF reviewed_count IS DISTINCT FROM current_row.detection_count THEN RETURN 'stale_review'; END IF;
    UPDATE public.incidents SET resolved=true,resolved_at=clock_timestamp(),resolved_by=session_user WHERE id=target_id;
    INSERT INTO public.incident_lifecycle_audit(incident_id,action,actor,severity,detection_count)
    VALUES(target_id,'resolved',session_user,current_row.severity,current_row.detection_count);
    RETURN 'resolved';
END
$$;
REVOKE ALL ON FUNCTION public.acknowledge_drift_incident(bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.resolve_drift_incident(bigint,bigint) FROM PUBLIC;
COMMIT;
