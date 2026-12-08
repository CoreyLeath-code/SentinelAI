"""Real PostgreSQL persistence contract using the native engine and HTTP API."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import psycopg2
from fastapi.testclient import TestClient
import server


class DriftPersistenceContract(unittest.TestCase):
    def test_versioned_window_events(self):
        dsn = os.environ["TEST_DRIFT_DATABASE_URL"]
        owner_dsn = os.environ["TEST_DRIFT_OWNER_URL"]
        token = "d" * 64
        headers = {"Authorization": "Bearer " + token}
        req = {
            "model_id": "persist-ci", "feature_name": "latency",
            "expected": [1, 2], "actual": [2, 1],
            "persistence": {
                "event_id": "drift-ci-1", "model_version": "v1",
                "baseline_version": "b1", "bin_schema_version": "bins1",
                "window_start": "2026-01-01T00:00:00Z",
                "window_end": "2026-01-01T01:00:00Z",
            },
        }

        def changed(**meta):
            return {**req, "persistence": {**req["persistence"], **meta}}
        with tempfile.TemporaryDirectory() as directory:
            binary = str(Path(directory) / "drift_engine")
            subprocess.run(["g++", "-std=c++17", "-O2", str(Path(__file__).with_name("drift_engine.cpp")), "-o", binary], check=True)
            with patch.object(server, "BINARY", binary), patch.dict(os.environ, {
                "DRIFT_AUTH_MODE": "required", "DRIFT_BEARER_TOKEN": token,
                "DRIFT_PERSISTENCE_ENABLED": "true", "DRIFT_DATABASE_URL": dsn,
                "DRIFT_PSI_THRESHOLD": "0.2", "DRIFT_KS_THRESHOLD": "0.1",
            }), TestClient(server.app) as client:
                def post(payload):
                    return client.post("/drift", json=payload, headers=headers)
                self.assertEqual(client.post("/drift", json=req).status_code, 401)
                self.assertEqual(post(changed(window_end="2025-01-01T00:00:00Z")).status_code, 422)
                self.assertEqual(post(changed(window_start="2026-01-01T00:00:00")).status_code, 422)
                with ThreadPoolExecutor(max_workers=3) as pool:
                    replies = list(pool.map(post, [req] * 3))
                for reply in replies:
                    self.assertEqual(reply.status_code, 200, reply.text)
                    self.assertEqual(reply.json()["persisted_event_id"], "drift-ci-1")
                self.assertEqual(post({**req, "actual": [1, 2]}).status_code, 409)
                self.assertEqual(post({**changed(event_id="drift-ci-conflict"), "expected": [3, 1]}).status_code, 409)
                self.assertEqual(post(changed(event_id="drift-ci-conflict", bin_schema_version="bins2")).status_code, 409)
                self.assertEqual(post({**changed(event_id="drift-ci-2", baseline_version="b2"), "expected": [3, 1]}).status_code, 200)
                self.assertEqual(post(changed(event_id="drift-ci-1", baseline_version="rollback")).status_code, 409)
                with patch.dict(os.environ, {"DRIFT_PERSISTENCE_ENABLED": "false"}):
                    self.assertEqual(post(req).status_code, 503)
                    stateless = post({k: v for k, v in req.items() if k != "persistence"})
                    self.assertEqual(stateless.status_code, 200)
                    self.assertNotIn("persisted_event_id", stateless.json())
                with patch.dict(os.environ, {"DRIFT_DATABASE_URL": "postgresql://127.0.0.1:1/unavailable"}):
                    self.assertEqual(post(changed(event_id="drift-ci-outage")).status_code, 503)
        owner = psycopg2.connect(owner_dsn)
        restricted = psycopg2.connect(dsn)
        try:
            with owner.cursor() as cur:
                cur.execute("SELECT event_id,baseline_version,contract_version,window_end-window_start FROM public.drift_scores ORDER BY event_id")
                rows = cur.fetchall()
                self.assertEqual([(r[0], r[1], r[2], r[3].total_seconds()) for r in rows], [
                    ("drift-ci-1", "b1", 2, 3600), ("drift-ci-2", "b2", 2, 3600)])
                cur.execute("SELECT baseline_version FROM public.drift_baseline_versions ORDER BY baseline_version")
                self.assertEqual(cur.fetchall(), [("b1",), ("b2",)])
            for statement in [
                "UPDATE public.drift_baseline_versions SET histogram='[]'",
                "DELETE FROM public.drift_scores",
                "SELECT features FROM public.inference_logs",
            ]:
                with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                    with restricted:
                        with restricted.cursor() as cur:
                            cur.execute(statement)
        finally:
            owner.close()
            restricted.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
