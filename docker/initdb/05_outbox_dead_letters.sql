-- Migration 005: dead letters remain in the bounded outbox, never silently deleted.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.firehose_outbox ADD COLUMN IF NOT EXISTS dead_lettered_at timestamptz;
ALTER TABLE public.firehose_outbox ADD COLUMN IF NOT EXISTS replay_count bigint NOT NULL DEFAULT 0;
ALTER TABLE public.firehose_outbox ADD COLUMN IF NOT EXISTS last_replayed_at timestamptz;
CREATE INDEX IF NOT EXISTS firehose_outbox_active_due_idx
    ON public.firehose_outbox (next_attempt_at, created_at) WHERE dead_lettered_at IS NULL;

-- One explicitly identified event per invocation. No raw payload access,
-- no dynamic SQL, and no capacity change: the dead letter already occupies a slot.
CREATE OR REPLACE FUNCTION public.replay_firehose_event(target_event_id text)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $$
BEGIN
    UPDATE public.firehose_outbox
       SET attempts=0, next_attempt_at=now(), lease_token=NULL, lease_until=NULL,
           dead_lettered_at=NULL, replay_count=replay_count+1, last_replayed_at=now()
     WHERE event_id=target_event_id AND dead_lettered_at IS NOT NULL;
    RETURN FOUND;
END
$$;
REVOKE ALL ON FUNCTION public.replay_firehose_event(text) FROM PUBLIC;
COMMIT;
