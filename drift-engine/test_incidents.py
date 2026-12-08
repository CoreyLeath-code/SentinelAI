"""Native API and PostgreSQL incident correlation contract."""
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import psycopg2
from fastapi.testclient import TestClient
import server


class DriftIncidentContract(unittest.TestCase):
    def test_incident_correlation(self):
        dsn = os.environ["TEST_DRIFT_DATABASE_URL"]
        owner_dsn = os.environ["TEST_DRIFT_OWNER_URL"]
        token = "i" * 64
        headers = {"Authorization": "Bearer " + token}

        def event(event_id, actual, baseline="b1", end="2026-01-01T01:00:00Z"):
            return {
                "model_id": "incident-ci", "feature_name": "latency",
                "expected": [0.5, 0.5], "actual": actual,
                "persistence": {
                    "event_id": event_id, "model_version": "v1",
                    "baseline_version": baseline, "bin_schema_version": "bins1",
                    "window_start": "2026-01-01T00:00:00Z", "window_end": end,
                },
            }

        owner = psycopg2.connect(owner_dsn)
        restricted = psycopg2.connect(dsn)
        owner.autocommit = True
        self.addCleanup(owner.close)
        self.addCleanup(restricted.close)

        def incidents():
            with owner.cursor() as cur:
                cur.execute("""
                    SELECT id,severity,detection_count,first_event_id,last_event_id,
                           extract(epoch FROM last_window_end)
                    FROM public.incidents WHERE model_id='incident-ci'
                    ORDER BY id
                """)
                return cur.fetchall()

        with tempfile.TemporaryDirectory() as directory:
            binary = str(Path(directory) / "drift_engine")
            subprocess.run(["g++", "-std=c++17", "-O2", str(Path(__file__).with_name("drift_engine.cpp")), "-o", binary], check=True)
            with patch.object(server, "BINARY", binary), patch.dict(os.environ, {
                "DRIFT_AUTH_MODE": "required", "DRIFT_BEARER_TOKEN": token,
                "DRIFT_PERSISTENCE_ENABLED": "true", "DRIFT_DATABASE_URL": dsn,
                "DRIFT_PSI_THRESHOLD": "0.2", "DRIFT_KS_THRESHOLD": "0.1",
            }), TestClient(server.app) as client:
                def post(payload):
                    response = client.post("/drift", json=payload, headers=headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    return response.json()

                self.assertFalse(post(event("incident-ci-normal", [0.5, 0.5]))["drift_detected"])
                self.assertEqual(incidents(), [])
                self.assertTrue(post(event("incident-ci-medium", [0.65, 0.35]))["drift_detected"])
                first = incidents()[0]
                self.assertEqual(first[1:5], ("medium", 1, "incident-ci-medium", "incident-ci-medium"))
                post(event("incident-ci-high", [0.85, 0.15], end="2026-01-01T02:00:00Z"))
                self.assertEqual(incidents()[0][1:3], ("high", 2))
                payloads = [event("incident-ci-critical", [1, 0]),
                            event("incident-ci-medium-2", [0.65, 0.35]),
                            event("incident-ci-high", [0.85, 0.15], end="2026-01-01T02:00:00Z")]
                with ThreadPoolExecutor(max_workers=3) as pool:
                    list(pool.map(post, payloads))
                rows = incidents()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0][0], first[0])
                self.assertEqual(rows[0][1:3], ("critical", 4))
                self.assertEqual(rows[0][5], first[5] + 3600)
                self.assertEqual(client.post("/drift", json=event("incident-ci-high", [1, 0]), headers=headers).status_code, 409)
                self.assertEqual(incidents()[0][2], 4)
                post(event("incident-ci-other-baseline", [0.65, 0.35], baseline="b2"))
                self.assertEqual(len(incidents()), 2)
                # An owner resolves the fixture; the next distinct detection starts a new incident.
                with owner.cursor() as cur:
                    cur.execute("UPDATE public.incidents SET resolved=true WHERE id=%s", (first[0],))
                post(event("incident-ci-after-resolution", [0.65, 0.35]))
                self.assertEqual(len(incidents()), 3)
                self.assertEqual(incidents()[-1][1:3], ("medium", 1))
                # Replaying an already persisted event must not open or update a new incident.
                post(event("incident-ci-medium", [0.65, 0.35]))
                self.assertEqual(incidents()[-1][2], 1)
                with owner.cursor() as cur:
                    cur.execute("""
                        SELECT observed_severity,count(*) FROM public.drift_incident_events
                        WHERE event_id LIKE 'incident-ci-%' GROUP BY observed_severity ORDER BY observed_severity
                    """)
                    self.assertEqual(cur.fetchall(), [("critical", 1), ("high", 1), ("medium", 4)])
                # Force incident insertion to fail: baseline and score must roll back too.
                with owner.cursor() as cur:
                    cur.execute("ALTER TABLE public.incidents ADD CONSTRAINT ci_forced_incident_failure CHECK (model_id IS DISTINCT FROM 'incident-ci-failure') NOT VALID")
                try:
                    payload = {**event("incident-ci-rollback", [0.65, 0.35]), "model_id": "incident-ci-failure"}
                    self.assertEqual(client.post("/drift", json=payload, headers=headers).status_code, 503)
                    with owner.cursor() as cur:
                        cur.execute("SELECT count(*) FROM public.drift_scores WHERE event_id='incident-ci-rollback'")
                        self.assertEqual(cur.fetchone()[0], 0)
                        cur.execute("SELECT count(*) FROM public.drift_baseline_versions WHERE model_id='incident-ci-failure'")
                        self.assertEqual(cur.fetchone()[0], 0)
                finally:
                    with owner.cursor() as cur:
                        cur.execute("ALTER TABLE public.incidents DROP CONSTRAINT ci_forced_incident_failure")
        for statement in [
            "UPDATE public.incidents SET resolved=true",
            "DELETE FROM public.drift_incident_events",
            "SELECT * FROM public.drift_incident_events",
        ]:
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                with restricted:
                    with restricted.cursor() as cur:
                        cur.execute(statement)


if __name__ == "__main__":
    unittest.main(verbosity=2)
