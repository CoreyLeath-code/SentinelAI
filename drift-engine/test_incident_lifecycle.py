"""PostgreSQL incident lifecycle and concurrent operator contract."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor

import psycopg2


class IncidentLifecycleContract(unittest.TestCase):
    def test_lifecycle(self):
        owner_dsn = os.environ["TEST_DRIFT_OWNER_URL"]
        drift_dsn = os.environ["TEST_DRIFT_DATABASE_URL"]
        operator_dsn = os.environ["TEST_INCIDENT_OPERATOR_URL"]
        owner = psycopg2.connect(owner_dsn)
        owner.autocommit = True
        self.addCleanup(owner.close)

        def query(dsn, statement, params=()):
            conn = psycopg2.connect(dsn)
            try:
                with conn:
                    with conn.cursor() as cur:
                        cur.execute(statement, params)
                        return cur.fetchall() if cur.description else None
            finally:
                conn.close()

        def detection(event_id, psi, ks):
            query(drift_dsn, """
                INSERT INTO public.drift_scores
                    (model_id,model_version,feature_name,baseline_version,bin_schema_version,
                     event_id,payload_sha256,window_start,window_end,contract_version,
                     psi,ks_stat,drift_detected,psi_threshold,ks_threshold)
                VALUES ('lifecycle-ci','v1','latency','b1','bins1',%s,'fixture',
                        '2026-01-01T00:00:00Z','2026-01-01T01:00:00Z',2,%s,%s,true,0.2,0.1)
            """, (event_id, psi, ks))

        def ack(incident_id):
            return query(operator_dsn, "SELECT public.acknowledge_drift_incident(%s)", (incident_id,))[0][0]

        def resolve(incident_id, count):
            return query(operator_dsn, "SELECT public.resolve_drift_incident(%s,%s)", (incident_id, count))[0][0]

        query(drift_dsn, """
            INSERT INTO public.drift_baseline_versions
                (model_id,model_version,feature_name,baseline_version,bin_schema_version,histogram)
            VALUES ('lifecycle-ci','v1','latency','b1','bins1','[0.5,0.5]')
        """)
        detection("lifecycle-ci-1", 0.25, 0.15)
        incident_id = query(operator_dsn, "SELECT id FROM public.incidents WHERE model_id='lifecycle-ci'")[0][0]
        self.assertEqual(resolve(incident_id, 1), "acknowledgment_required")
        self.assertEqual(ack(-1), "not_found")
        self.assertEqual(resolve(-1, 1), "not_found")
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(ack, [incident_id] * 4))
        self.assertEqual(sorted(outcomes), ["acknowledged"] + ["already_acknowledged"] * 3)
        detection("lifecycle-ci-2", 1.2, 0.65)
        self.assertEqual(resolve(incident_id, 1), "stale_review")
        self.assertEqual(resolve(incident_id, None), "stale_review")

        # A failed audit write must roll back the state transition as well.
        with owner.cursor() as cur:
            cur.execute("ALTER TABLE public.incident_lifecycle_audit ADD CONSTRAINT ci_fail_resolution CHECK (action <> 'resolved') NOT VALID")
        try:
            with self.assertRaises(psycopg2.errors.CheckViolation):
                resolve(incident_id, 2)
            self.assertEqual(query(operator_dsn, "SELECT resolved,resolved_at FROM public.incidents WHERE id=%s", (incident_id,)), [(False, None)])
        finally:
            with owner.cursor() as cur:
                cur.execute("ALTER TABLE public.incident_lifecycle_audit DROP CONSTRAINT ci_fail_resolution")

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _: resolve(incident_id, 2), range(4)))
        self.assertEqual(sorted(outcomes), ["already_resolved"] * 3 + ["resolved"])
        self.assertEqual(ack(incident_id), "already_resolved")
        self.assertEqual(query(operator_dsn, """
            SELECT resolved,acknowledged_by,resolved_by,acknowledged_at<=resolved_at,severity,detection_count
            FROM public.incidents WHERE id=%s
        """, (incident_id,)), [(True, "sentinel_incident_operator", "sentinel_incident_operator", True, "critical", 2)])
        self.assertEqual(query(operator_dsn, """
            SELECT action,actor,severity,detection_count FROM public.incident_lifecycle_audit
            WHERE incident_id=%s ORDER BY id
        """, (incident_id,)), [
            ("opened", "sentinel_drift", "medium", 1),
            ("acknowledged", "sentinel_incident_operator", "medium", 1),
            ("escalated", "sentinel_drift", "critical", 2),
            ("resolved", "sentinel_incident_operator", "critical", 2),
        ])
        detection("lifecycle-ci-3", 0.25, 0.15)
        self.assertEqual(query(operator_dsn, """
            SELECT resolved,acknowledged_at,resolved_at,detection_count
            FROM public.incidents WHERE model_id='lifecycle-ci' ORDER BY id DESC LIMIT 1
        """), [(False, None, None, 1)])
        for dsn, statement in [
            (drift_dsn, "SELECT public.acknowledge_drift_incident(1)"),
            (drift_dsn, "SELECT public.resolve_drift_incident(1,1)"),
            (operator_dsn, "UPDATE public.incidents SET resolved=true"),
            (operator_dsn, "DELETE FROM public.incident_lifecycle_audit"),
            (operator_dsn, "INSERT INTO public.incident_lifecycle_audit(incident_id,action,actor,severity,detection_count) VALUES (1,'resolved','fake','medium',1)"),
            (operator_dsn, "SELECT details FROM public.incidents"),
            (operator_dsn, "SELECT histogram FROM public.drift_baseline_versions"),
        ]:
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                query(dsn, statement)


if __name__ == "__main__":
    unittest.main(verbosity=2)
