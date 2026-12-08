-- Explicit owner maintenance; export any required delivery evidence first.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='10s';
SELECT public.prune_completed_incident_notifications() AS removed_completed_notifications;
COMMIT;
