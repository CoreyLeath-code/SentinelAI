-- Migration 003: opt-in durable capture, no external delivery worker yet.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE IF NOT EXISTS public.firehose_outbox (
    event_id text PRIMARY KEY REFERENCES public.inference_logs(event_id) ON DELETE RESTRICT,
    payload bytea NOT NULL CHECK (octet_length(payload) BETWEEN 1 AND 1024000),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS public.firehose_outbox_budget (
    singleton boolean PRIMARY KEY CHECK (singleton),
    pending_count integer NOT NULL CHECK (pending_count BETWEEN 0 AND 10000),
    pending_bytes bigint NOT NULL CHECK (pending_bytes BETWEEN 0 AND 268435456)
);
INSERT INTO public.firehose_outbox_budget (singleton,pending_count,pending_bytes)
VALUES (true,0,0) ON CONFLICT (singleton) DO NOTHING;
COMMIT;
