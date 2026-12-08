-- Optional owner-only maintenance. Export required audit history first.
-- Never deletes primary events or outbox payloads. One bounded transaction.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '10s';
WITH expired AS (
    SELECT id FROM public.firehose_recovery_audit
    WHERE recorded_at < now()-interval '180 days'
    ORDER BY recorded_at,id FOR UPDATE SKIP LOCKED LIMIT 1000
)
DELETE FROM public.firehose_recovery_audit AS a
USING expired WHERE a.id=expired.id;
COMMIT;
