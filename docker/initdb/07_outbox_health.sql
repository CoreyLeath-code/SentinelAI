-- Migration 007: expose aggregate queue health, never individual payloads.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE OR REPLACE FUNCTION public.firehose_outbox_health()
RETURNS TABLE (
    queued_records bigint, queued_bytes bigint, dead_letters bigint,
    retrying_records bigint, expired_leases bigint, oldest_active_seconds double precision,
    ledger_consistent boolean
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog
AS $$
    SELECT q.records, q.bytes, q.dead, q.retrying, q.expired,
           q.oldest, (b.pending_count=q.records AND b.pending_bytes=q.bytes)
    FROM public.firehose_outbox_budget b
    CROSS JOIN (
        SELECT count(*) AS records, coalesce(sum(octet_length(payload)),0)::bigint AS bytes,
               count(*) FILTER (WHERE dead_lettered_at IS NOT NULL) AS dead,
               count(*) FILTER (WHERE dead_lettered_at IS NULL AND attempts>0 AND lease_token IS NULL) AS retrying,
               count(*) FILTER (WHERE dead_lettered_at IS NULL AND lease_until<=now()) AS expired,
               coalesce(greatest(0,extract(epoch FROM now()-(min(created_at) FILTER (WHERE dead_lettered_at IS NULL)))),0)::double precision AS oldest
        FROM public.firehose_outbox
    ) q WHERE b.singleton;
$$;
REVOKE ALL ON FUNCTION public.firehose_outbox_health() FROM PUBLIC;
COMMIT;
