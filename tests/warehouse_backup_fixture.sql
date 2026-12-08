-- Synthetic fixture for the isolated backup drill. Never use against live data.
BEGIN;
INSERT INTO public.inference_logs(model_id,model_version,event_id,payload_sha256)
VALUES ('backup-ci','v1','backup-ci-1','fixture-1'),('backup-ci','v1','backup-ci-2','fixture-2');
INSERT INTO public.firehose_outbox(event_id,payload)
VALUES ('backup-ci-1',convert_to('synthetic pending','UTF8')),
       ('backup-ci-2',convert_to('synthetic quarantine','UTF8'));
UPDATE public.firehose_outbox_budget
SET pending_count=2,pending_bytes=(SELECT sum(octet_length(payload)) FROM public.firehose_outbox)
WHERE singleton;
UPDATE public.firehose_outbox SET attempts=10,dead_lettered_at=now() WHERE event_id='backup-ci-2';
INSERT INTO public.drift_baseline_versions(model_id,model_version,feature_name,baseline_version,bin_schema_version,histogram)
VALUES ('backup-ci','v1','latency','b1','bins1','[0.5,0.5]');
INSERT INTO public.drift_scores(model_id,model_version,feature_name,baseline_version,bin_schema_version,
 event_id,payload_sha256,window_start,window_end,contract_version,psi,ks_stat,drift_detected,psi_threshold,ks_threshold)
VALUES ('backup-ci','v1','latency','b1','bins1','backup-drift-1','fixture',
 '2026-01-01T00:00:00Z','2026-01-01T01:00:00Z',2,0.25,0.15,true,0.2,0.1);
SELECT public.acknowledge_drift_incident(id) FROM public.incidents WHERE model_id='backup-ci';
INSERT INTO public.incident_summaries(incident_id,summary,model_used)
SELECT id,'synthetic advisory','stub' FROM public.incidents WHERE model_id='backup-ci';
-- Deliver the opening notification but leave acknowledgment pending.
SELECT public.receive_incident_notification(audit_id) FROM public.incident_notification_outbox ORDER BY audit_id LIMIT 1;
UPDATE public.incident_notification_outbox SET delivered_at=now()
WHERE audit_id=(SELECT min(audit_id) FROM public.incident_notification_outbox);
COMMIT;
DO $$
BEGIN
 IF (SELECT count(*) FROM public.incident_lifecycle_audit)<>2 OR
    (SELECT count(*) FROM public.incident_notification_receipts)<>1 OR
    (SELECT pending FROM public.incident_notification_health())<>1 OR
    NOT (SELECT ledger_consistent FROM public.incident_notification_health()) OR
    NOT (SELECT ledger_consistent FROM public.firehose_outbox_health()) THEN
   RAISE EXCEPTION 'invalid backup fixture';
 END IF;
END $$;
