-- Migration 002: additive, backward-compatible event identity.
-- Apply as warehouse owner before deploying new ingestion binaries.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.inference_logs ADD COLUMN IF NOT EXISTS event_id text;
ALTER TABLE public.inference_logs ADD COLUMN IF NOT EXISTS payload_sha256 text;
CREATE UNIQUE INDEX IF NOT EXISTS inference_logs_event_id_uq ON public.inference_logs (event_id);
-- Historical rows retain NULL identity; old clients/binaries may still insert.
COMMIT;
