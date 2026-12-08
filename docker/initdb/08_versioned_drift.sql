-- Migration 008: immutable versioned baseline and idempotent window scores.
BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE IF NOT EXISTS public.drift_baseline_versions (
    model_id text NOT NULL CHECK (length(model_id) BETWEEN 1 AND 128),
    model_version text NOT NULL CHECK (length(model_version) BETWEEN 1 AND 128),
    feature_name text NOT NULL CHECK (length(feature_name) BETWEEN 1 AND 128),
    baseline_version text NOT NULL CHECK (length(baseline_version) BETWEEN 1 AND 128),
    bin_schema_version text NOT NULL CHECK (length(bin_schema_version) BETWEEN 1 AND 128),
    histogram jsonb NOT NULL CHECK (jsonb_typeof(histogram)='array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(model_id,model_version,feature_name,baseline_version)
);
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS event_id text;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS payload_sha256 text;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS model_version text;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS baseline_version text;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS bin_schema_version text;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS window_start timestamptz;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS window_end timestamptz;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS contract_version integer;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS psi_threshold double precision;
ALTER TABLE public.drift_scores ADD COLUMN IF NOT EXISTS ks_threshold double precision;
CREATE UNIQUE INDEX IF NOT EXISTS drift_scores_event_id_uq ON public.drift_scores(event_id);
CREATE INDEX IF NOT EXISTS drift_scores_model_window_idx
    ON public.drift_scores(model_id,model_version,feature_name,window_end DESC);
-- Existing stateless/legacy rows remain valid because nullable foreign keys
-- are skipped; new versioned scores always reference their immutable baseline.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='drift_scores_baseline_version_fk' AND conrelid='public.drift_scores'::regclass) THEN
        ALTER TABLE public.drift_scores ADD CONSTRAINT drift_scores_baseline_version_fk
        FOREIGN KEY(model_id,model_version,feature_name,baseline_version)
        REFERENCES public.drift_baseline_versions(model_id,model_version,feature_name,baseline_version);
    END IF;
END
$$;
REVOKE ALL ON public.drift_baseline_versions FROM PUBLIC;
COMMIT;
