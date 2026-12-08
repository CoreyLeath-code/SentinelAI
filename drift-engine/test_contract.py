"""Native and HTTP contract checks; run with unittest from the repository root."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("sentinel_drift_server", HERE / "server.py")
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)


class DriftContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.binary = str(Path(cls.directory.name) / "drift_engine")
        flags = ["-std=c++17", "-Wall", "-Wextra", "-Werror"]
        if os.environ.get("DRIFT_SANITIZE") == "1":
            flags += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-fno-pie", "-no-pie"]
        subprocess.run(["g++", *flags, str(HERE / "drift_engine.cpp"), "-o", cls.binary], check=True)
        cls.client = TestClient(server.app)
        cls.addClassCleanup(cls.client.close)

    def native(self, payload):
        return subprocess.run([self.binary], input=payload, text=True, capture_output=True, timeout=10, check=False)

    def test_native_api_parity(self):
        cases = [([1, 1], [1, 1]), ([0.2, 0.8], [0.8, 0.2]), ([0, 1], [1, 0]), ([0.5, 0.5], [0.49, 0.51])]
        with patch.object(server, "BINARY", self.binary):
            for expected, actual in cases:
                with self.subTest(expected=expected, actual=actual):
                    payload = {"expected": expected, "actual": actual}
                    native = self.native(json.dumps(payload))
                    self.assertEqual(native.returncode, 0, native.stderr)
                    score = json.loads(native.stdout)
                    response = self.client.post("/drift", json=payload)
                    self.assertEqual(response.status_code, 200, response.text)
                    for key, value in score.items():
                        self.assertEqual(response.json()[key], value)
                    self.assertEqual(score["drift_detected"], score["psi"] > 0.2 or score["ks_stat"] > 0.1)

    def test_native_rejects_invalid_payloads(self):
        invalid = [
            '{}', '{"expected":[],"actual":[]}', '{"expected":[1],"actual":[1,2]}',
            '{"expected":[-1,2],"actual":[1,2]}', '{"expected":[NaN],"actual":[1]}',
            '{"expected":[1e999],"actual":[1]}', '{"expected":[0],"actual":[1]}',
            '{"expected":[1junk],"actual":[1]}', '{"expected":[01],"actual":[1]}',
            '{"expected":[1,],"actual":[1]}', '{"expected":[1],"actual":[1]}junk',
            '{"expected":[1],"expected":[1]}', '{"expected":[true],"actual":[1]}',
            json.dumps({"expected": [1] * 4097, "actual": [1] * 4097}),
            " " * (1024 * 1024 + 1),
        ]
        for payload in invalid:
            with self.subTest(payload=payload[:80]):
                proc = self.native(payload)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("error", json.loads(proc.stdout))

    def test_api_rejects_invalid_histograms_without_native_call(self):
        invalid = [([], []), ([1], [1, 2]), ([-1, 2], [1, 2]), ([0], [1]),
                   (["1"], [1]), ([True], [1]), ([1] * 4097, [1] * 4097)]
        with patch.object(server.subprocess, "run") as run:
            for expected, actual in invalid:
                response = self.client.post("/drift", json={"expected": expected, "actual": actual})
                self.assertEqual(response.status_code, 422, response.text)
            response = self.client.post("/drift", content='{"expected":[NaN],"actual":[1]}',
                                        headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 422)
            run.assert_not_called()

    def test_body_limit(self):
        response = self.client.post("/drift", content=b" " * (server.MAX_BODY_BYTES + 1))
        self.assertEqual(response.status_code, 413)

    def test_readiness_and_sanitized_failures(self):
        with patch.object(server, "BINARY", self.binary):
            self.assertEqual(self.client.get("/ready").status_code, 200)
        with patch.object(server, "BINARY", self.binary + ".missing"):
            self.assertEqual(self.client.get("/ready").status_code, 503)
        with patch.object(server.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 1, stdout=b"", stderr=b"private diagnostic"
        )):
            response = self.client.post("/drift", json={"expected": [1], "actual": [1]})
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("private diagnostic", response.text)

    def test_busy_and_timeout_release_slots(self):
        payload = {"expected": [1], "actual": [1]}
        with patch.object(server.subprocess, "run", side_effect=subprocess.TimeoutExpired("engine", 10)):
            self.assertEqual(self.client.post("/drift", json=payload).status_code, 504)
        for _ in range(4):
            self.assertTrue(server.NATIVE_SLOTS.acquire(blocking=False))
        try:
            self.assertEqual(self.client.post("/drift", json=payload).status_code, 503)
        finally:
            for _ in range(4):
                server.NATIVE_SLOTS.release()


if __name__ == "__main__":
    unittest.main()
