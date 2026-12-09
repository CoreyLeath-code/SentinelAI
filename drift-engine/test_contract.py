"""Native and HTTP contract checks; run with unittest from the repository root."""
import importlib.util
import json
import os
import random
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("sentinel_drift_server", HERE / "server.py")
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)
REFERENCE_SPEC = importlib.util.spec_from_file_location(
    'drift_reference', HERE.parent / 'benchmarks' / 'run_benchmark.py'
)
reference = importlib.util.module_from_spec(REFERENCE_SPEC)
REFERENCE_SPEC.loader.exec_module(reference)


class DriftContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env_patch = patch.dict(os.environ, {"DRIFT_PSI_THRESHOLD": "0.2", "DRIFT_KS_THRESHOLD": "0.1", "DRIFT_AUTH_MODE": "local"})
        cls.env_patch.start()
        cls.addClassCleanup(cls.env_patch.stop)
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.binary = str(Path(cls.directory.name) / "drift_engine")
        external = os.environ.get("DRIFT_TEST_BINARY")
        if external:
            if os.environ.get("DRIFT_SANITIZE") == "1":
                raise RuntimeError("external coverage binary must not replace sanitizer build")
            cls.binary = str(Path(external).resolve(strict=True))
        else:
            flags = ["-std=c++17", "-Wall", "-Wextra", "-Werror"]
            if os.environ.get("DRIFT_SANITIZE") == "1":
                flags += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-fno-pie", "-no-pie"]
            subprocess.run(["g++", *flags, str(HERE / "drift_engine.cpp"), "-o", cls.binary], check=True)
        cls.client = TestClient(server.app)
        cls.addClassCleanup(cls.client.close)

    def native(self, payload):
        return subprocess.run([self.binary], input=payload, text=True, capture_output=True, timeout=10, check=False)

    def test_explicit_route_inventory(self):
        routes = {(route.path, method) for route in server.app.routes
                  for method in getattr(route, "methods", set())}
        self.assertEqual(routes, {("/health", "GET"), ("/ready", "GET"), ("/metrics", "GET"), ("/drift", "POST")})
        for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_authentication_precedes_body_and_native_execution(self):
        token = "d" * 64
        payload = {"expected": [1], "actual": [1]}
        with patch.dict(os.environ, {"DRIFT_AUTH_MODE": "required", "DRIFT_BEARER_TOKEN": ""}):
            self.assertEqual(self.client.post("/drift", json=payload).status_code, 503)
        with patch.dict(os.environ, {"DRIFT_AUTH_MODE": "unknown", "DRIFT_BEARER_TOKEN": token}):
            self.assertEqual(self.client.post("/drift", json=payload).status_code, 503)
        with patch.dict(os.environ, {"DRIFT_AUTH_MODE": "required", "DRIFT_BEARER_TOKEN": token}):
            with patch.object(server.subprocess, "run") as run:
                for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic " + token}):
                    result = self.client.post("/drift", content=b"not JSON", headers=headers)
                    self.assertEqual(result.status_code, 401)
                    self.assertEqual(result.headers["WWW-Authenticate"], "Bearer")
                duplicate = [("Authorization", "Bearer " + token)] * 2
                self.assertEqual(self.client.post("/drift", json=payload, headers=duplicate).status_code, 401)
                run.assert_not_called()
            with patch.object(server, "BINARY", self.binary):
                result = self.client.post("/drift", json=payload, headers={"Authorization": "Bearer " + token})
                self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_operation_http_metrics_include_auth_failures(self):
        def count(code):
            return REGISTRY.get_sample_value("drift_http_requests_total", {"code": code}) or 0

        before = {code: count(code) for code in ("401", "503")}
        duration = REGISTRY.get_sample_value("drift_http_request_seconds_count") or 0
        with patch.dict(os.environ, {"DRIFT_AUTH_MODE": "required", "DRIFT_BEARER_TOKEN": "m" * 64}):
            self.assertEqual(self.client.post("/drift", content=b"invalid").status_code, 401)
        with patch.dict(os.environ, {"DRIFT_AUTH_MODE": "required", "DRIFT_BEARER_TOKEN": ""}):
            self.assertEqual(self.client.post("/drift", content=b"invalid").status_code, 503)
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(count("401"), before["401"] + 1)
        self.assertEqual(count("503"), before["503"] + 1)
        self.assertEqual(REGISTRY.get_sample_value("drift_http_request_seconds_count"), duration + 2)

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

    def test_reference_parity_and_invariants(self):
        rng = random.Random(20261208)
        cases = [([0, 1], [1, 0]), ([1, 2], [10, 20]), ([1], [7])]
        for _ in range(32):
            n = rng.randint(2, 64)
            e = [rng.random() if rng.random() > 0.2 else 0 for _ in range(n)]
            a = [rng.random() if rng.random() > 0.2 else 0 for _ in range(n)]
            e[0], a[0] = 1, 1
            cases.append((e, a))
        with patch.object(server, "BINARY", self.binary):
            for e, a in cases:
                with self.subTest(bins=len(e)):
                    p = {"expected": e, "actual": a}
                    proc = self.native(json.dumps(p))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    score = json.loads(proc.stdout)
                    psi, ks, drift = reference.score(e, a)
                    self.assertAlmostEqual(score["psi"], psi, places=10)
                    self.assertAlmostEqual(score["ks_stat"], ks, places=10)
                    self.assertEqual(score["drift_detected"], drift)
                    self.assertEqual(score["contract_version"], 2)
                    api = self.client.post("/drift", json=p)
                    self.assertEqual(api.status_code, 200)
                    self.assertEqual(api.json()["psi"], score["psi"])
                    scaled = json.loads(self.native(json.dumps(
                        {"expected": [v * 3 for v in e], "actual": [v * 7 for v in a]}
                    )).stdout)
                    self.assertAlmostEqual(scaled["psi"], psi, places=10)
                    self.assertAlmostEqual(scaled["ks_stat"], ks, places=10)
                    swapped = reference.score(a, e)
                    self.assertAlmostEqual(swapped[0], psi, places=10)
                    self.assertAlmostEqual(swapped[1], ks, places=10)
        self.assertGreater(reference.score([0, 1], [1, 0])[0], 0)
        self.assertEqual(reference.score([1, 2], [10, 20]), (0.0, 0.0, False))

    def test_configured_thresholds_and_strict_comparison(self):
        payload = {"expected": [0, 1], "actual": [1, 0]}
        with patch.dict(os.environ, {"DRIFT_PSI_THRESHOLD": "100", "DRIFT_KS_THRESHOLD": "1"}):
            proc = self.native(json.dumps(payload))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertFalse(result["drift_detected"])
            self.assertEqual(result["ks_stat"], 1)
            self.assertEqual(result["ks_threshold"], 1)
            with patch.object(server, "BINARY", self.binary):
                response = self.client.post("/drift", json=payload)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.json()["drift_detected"])
        with patch.dict(os.environ, {"DRIFT_PSI_THRESHOLD": "nan"}):
            self.assertEqual(self.native(json.dumps(payload)).returncode, 3)
            with patch.object(server, "BINARY", self.binary):
                self.assertEqual(self.client.post("/drift", json=payload).status_code, 503)
        with patch.dict(os.environ, {"DRIFT_KS_THRESHOLD": "1.01"}):
            self.assertEqual(self.native(json.dumps(payload)).returncode, 3)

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
