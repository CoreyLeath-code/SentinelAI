-- Migration 009: transactionally correlate detected versioned drift into incidents.
BEGIN;
SET LOCAL lock_timeout='5s';
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS model_id text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS model_version text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS feature_name text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS baseline_version text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS bin_schema_version text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS first_event_id text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS last_event_id text;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS detection_count bigint NOT NULL DEFAULT 0;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS last_window_end timestamptz;
ALTER TABLE public.incidents ADD COLUMN IF NOT EXISTS last_detected_at timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS incidents_open_drift_uq
    ON public.incidents(model_id,model_version,feature_name,baseline_version,bin_schema_version)
    WHERE type='model_drift' AND resolved=false;
CREATE TABLE IF NOT EXISTS public.drift_incident_events (
    event_id text PRIMARY KEY REFERENCES public.drift_scores(event_id) ON DELETE RESTRICT,
    incident_id bigint NOT NULL REFERENCES public.incidents(id) ON DELETE RESTRICT,
    observed_severity text NOT NULL CHECK (observed_severity IN ('medium','high','critical')),
    linked_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS drift_incident_events_incident_idx ON public.drift_incident_events(incident_id);
REVOKE ALL ON public.drift_incident_events FROM PUBLIC;

-- Policy v1: fixed reference severity bands, applied only to detected events.
-- All writes participate in the enclosing score transaction.
CREATE OR REPLACE FUNCTION public.correlate_drift_incident()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $$
DECLARE
    level text;
    linked_incident bigint;
BEGIN
    IF NOT NEW.drift_detected OR NEW.event_id IS NULL OR NEW.model_version IS NULL
       OR NEW.baseline_version IS NULL OR NEW.bin_schema_version IS NULL
       OR NEW.window_end IS NULL OR NEW.contract_version IS DISTINCT FROM 2 THEN
        RETURN NEW;
    END IF;
    IF NEW.psi IS NULL OR NEW.ks_stat IS NULL OR NEW.psi < 0 OR NEW.psi >= 'Infinity'::double precision
       OR NEW.ks_stat < 0 OR NEW.ks_stat > 1 THEN
        RAISE EXCEPTION 'invalid persisted drift statistics';
    END IF;
    level := CASE WHEN NEW.psi >= 1.0 OR NEW.ks_stat >= 0.6 THEN 'critical'
                  WHEN NEW.psi >= 0.5 OR NEW.ks_stat >= 0.3 THEN 'high'
                  ELSE 'medium' END;
    INSERT INTO public.incidents AS i
        (type,severity,model_id,model_version,feature_name,baseline_version,bin_schema_version,
         first_event_id,last_event_id,detection_count,last_window_end,last_detected_at)
    VALUES ('model_drift',level,NEW.model_id,NEW.model_version,NEW.feature_name,NEW.baseline_version,
            NEW.bin_schema_version,NEW.event_id,NEW.event_id,1,NEW.window_end,clock_timestamp())
    ON CONFLICT (model_id,model_version,feature_name,baseline_version,bin_schema_version)
        WHERE type='model_drift' AND resolved=false
    DO UPDATE SET
        severity=CASE WHEN i.severity='critical' OR EXCLUDED.severity='critical' THEN 'critical'
                      WHEN i.severity='high' OR EXCLUDED.severity='high' THEN 'high'
                      ELSE 'medium' END,
        detection_count=i.detection_count+1,
        last_event_id=EXCLUDED.last_event_id,
        last_window_end=greatest(i.last_window_end,EXCLUDED.last_window_end),
        last_detected_at=greatest(i.last_detected_at,EXCLUDED.last_detected_at)
    RETURNING id INTO linked_incident;
    INSERT INTO public.drift_incident_events(event_id,incident_id,observed_severity)
    VALUES (NEW.event_id,linked_incident,level);
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.correlate_drift_incident() FROM PUBLIC;
DROP TRIGGER IF EXISTS correlate_drift_incident_trigger ON public.drift_scores;
CREATE TRIGGER correlate_drift_incident_trigger AFTER INSERT ON public.drift_scores
FOR EACH ROW EXECUTE FUNCTION public.correlate_drift_incident();
COMMIT;
