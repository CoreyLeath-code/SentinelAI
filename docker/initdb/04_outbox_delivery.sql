-- Migration 004: leased delivery and bounded retry schedule.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.firehose_outbox ADD COLUMN IF NOT EXISTS attempts integer NOT NULL DEFAULT 0;
ALTER TABLE public.firehose_outbox ADD COLUMN IF NOT EXISTS next_attempt_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE public.firehose_outbox ADD COLUMN IF NOT EXISTS lease_token text;
ALTER TABLE public.firehose_outbox ADD COLUMN IF NOT EXISTS lease_until timestamptz;
CREATE INDEX IF NOT EXISTS firehose_outbox_due_idx ON public.firehose_outbox (next_attempt_at, created_at);
COMMIT;
