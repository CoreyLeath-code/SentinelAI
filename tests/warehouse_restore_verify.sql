-- Continue operations on the restored database, with the restored role boundaries.
BEGIN;
SET LOCAL ROLE sentinel_drift;
INSERT INTO public.drift_scores(model_id,model_version,feature_name,baseline_version,bin_schema_version,
 event_id,payload_sha256,window_start,window_end,contract_version,psi,ks_stat,drift_detected,psi_threshold,ks_threshold)
VALUES ('backup-ci','v1','latency','b1','bins1','backup-drift-2','fixture',
 '2026-01-01T01:00:00Z','2026-01-01T02:00:00Z',2,1.2,0.65,true,0.2,0.1)
ON CONFLICT(event_id) DO NOTHING;
RESET ROLE;
DO $$
DECLARE identity bigint; lease uuid := '2db2c9d0-7a46-42af-9dd2-97c1b8021111'; item bigint;
BEGIN
 SELECT id INTO STRICT identity FROM public.incidents WHERE model_id='backup-ci';
 IF (SELECT detection_count FROM public.incidents WHERE id=identity)<>2 THEN
   RAISE EXCEPTION 'restored incident correlation failed';
 END IF;
 IF public.resolve_drift_incident(identity,1)<>'stale_review' OR
    public.resolve_drift_incident(identity,2)<>'resolved' THEN
   RAISE EXCEPTION 'restored operator resolution failed';
 END IF;
 LOOP
   SELECT audit_id INTO item FROM public.claim_incident_notification(lease);
   EXIT WHEN NOT FOUND;
   IF NOT public.receive_incident_notification(item) OR
      NOT public.settle_incident_notification(item,lease,true) THEN
     RAISE EXCEPTION 'restored notification delivery failed';
   END IF;
 END LOOP;
 IF (SELECT count(*) FROM public.incident_lifecycle_audit)<>4 OR
    (SELECT count(*) FROM public.incident_notification_receipts)<>4 OR
    (SELECT pending FROM public.incident_notification_health())<>0 OR
    NOT (SELECT ledger_consistent FROM public.incident_notification_health()) OR
    NOT (SELECT ledger_consistent FROM public.firehose_outbox_health()) THEN
   RAISE EXCEPTION 'restored queue integrity failed';
 END IF;
END $$;
COMMIT;
