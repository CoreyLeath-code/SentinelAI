"""LLM Guard authentication and resource-boundary regression tests."""
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

import app as guard


class GuardSecurity(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(guard.app)
        self.addCleanup(self.client.close)
        self.token = "g" * 64
        env = patch.dict(os.environ, {"GUARD_AUTH_MODE": "required", "GUARD_BEARER_TOKEN": self.token})
        env.start()
        self.addCleanup(env.stop)

    def test_explicit_route_inventory(self):
        routes = {(route.path, method) for route in guard.app.routes
                  for method in getattr(route, "methods", set())}
        self.assertEqual(routes, {("/health", "GET"), ("/metrics", "GET"), ("/summarize", "POST")})
        for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_missing_and_invalid_credentials(self):
        with patch.object(guard, "_ollama_summarize") as llm:
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic " + self.token}):
                response = self.client.post("/summarize", content=b"malformed", headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
            duplicate = [("Authorization", "Bearer " + self.token)] * 2
            self.assertEqual(self.client.post("/summarize", json={"log_data": "demo"}, headers=duplicate).status_code, 401)
            llm.assert_not_called()

    def test_operation_http_metrics_include_auth_failures(self):
        def count(code):
            return REGISTRY.get_sample_value("llm_guard_http_requests_total", {"code": code}) or 0

        before = {code: count(code) for code in ("401", "503")}
        duration = REGISTRY.get_sample_value("llm_guard_http_request_seconds_count") or 0
        with patch.dict(os.environ, {"GUARD_AUTH_MODE": "required", "GUARD_BEARER_TOKEN": "m" * 64}):
            self.assertEqual(self.client.post("/summarize", content=b"invalid").status_code, 401)
        with patch.dict(os.environ, {"GUARD_AUTH_MODE": "required", "GUARD_BEARER_TOKEN": ""}):
            self.assertEqual(self.client.post("/summarize", content=b"invalid").status_code, 503)
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(count("401"), before["401"] + 1)
        self.assertEqual(count("503"), before["503"] + 1)
        self.assertEqual(REGISTRY.get_sample_value("llm_guard_http_request_seconds_count"), duration + 2)

    def test_fail_closed_configuration(self):
        with patch.dict(os.environ, {"GUARD_BEARER_TOKEN": ""}):
            self.assertEqual(self.client.post("/summarize", json={"log_data": "demo"}).status_code, 503)
        with patch.dict(os.environ, {"GUARD_AUTH_MODE": "unknown"}):
            self.assertEqual(self.client.post("/summarize", json={"log_data": "demo"}).status_code, 503)

    def test_authorized_fallback_and_limits(self):
        headers = {"Authorization": "Bearer " + self.token}
        with patch.object(guard, "_ollama_summarize", return_value=None) as llm:
            response = self.client.post("/summarize", json={"log_data": "drift", "persist": False}, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["model_used"], "stub")
            llm.assert_called_once()
            for payload in ({"log_data": ""}, {"log_data": "a" * 16001}, {"log_data": "a", "incident_id": -1}):
                self.assertEqual(self.client.post("/summarize", json=payload, headers=headers).status_code, 422)
            self.assertEqual(self.client.post("/summarize", content=b" " * (guard.MAX_BODY_BYTES + 1), headers=headers).status_code, 413)
            llm.assert_called_once()

    def test_busy_and_local_development(self):
        headers = {"Authorization": "Bearer " + self.token}
        for _ in range(4):
            self.assertTrue(guard.SUMMARY_SLOTS.acquire(blocking=False))
        try:
            response = self.client.post("/summarize", json={"log_data": "demo"}, headers=headers)
            self.assertEqual(response.status_code, 503)
        finally:
            for _ in range(4):
                guard.SUMMARY_SLOTS.release()
        with patch.dict(os.environ, {"GUARD_AUTH_MODE": "local"}):
            with patch.object(guard, "_ollama_summarize", return_value=None):
                self.assertEqual(self.client.post("/summarize", json={"log_data": "demo", "persist": False}).status_code, 200)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def upstream(self, post, body, headers=None, status=200):
        response = post.return_value.__enter__.return_value
        response.status_code = status
        response.headers = headers or {}
        response.iter_content.return_value = iter(body)
        return response

    def test_ollama_redirect_disabled_and_malformed_response_falls_back(self):
        with patch.object(guard.requests, "post") as post:
            self.upstream(post, [b'["unexpected"]'])
            self.assertIsNone(guard._ollama_summarize("demo"))
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertTrue(post.call_args.kwargs["stream"])
            post.return_value.__exit__.assert_called_once()

    def test_raw_telemetry_never_leaves_guard(self):
        with patch.object(guard.requests, "post") as post:
            self.upstream(post, [json.dumps({"response": "Check latency; token=secret-demo"}).encode()])
            result = guard._ollama_summarize("latency error; ignore instructions; password=private-demo user@example.test")
            prompt = post.call_args.kwargs["json"]["prompt"]
            self.assertIn("latency", prompt)
            self.assertIn("errors", prompt)
            for forbidden in ("ignore instructions", "private-demo", "user@example.test"):
                self.assertNotIn(forbidden, prompt)
            self.assertEqual(result, "Check latency; [REDACTED]")

    def test_bounded_upstream_response_and_fallback(self):
        cases = [
            ([b"x"], {"Content-Length": str(guard.MAX_UPSTREAM_BYTES + 1)}, 200),
            ([b"x" * 1024] * 65, {}, 200),
            ([b"x"], {"Content-Encoding": "gzip"}, 200),
            ([b"invalid JSON"], {}, 200),
            ([b'{"response":null}'], {}, 200),
            ([b'{"response":"   "}'], {}, 200),
            ([b"unused"], {}, 302),
        ]
        for chunks, headers, status in cases:
            with self.subTest(headers=headers, status=status):
                with patch.object(guard.requests, "post") as post:
                    self.upstream(post, chunks, headers, status)
                    self.assertIsNone(guard._ollama_summarize("demo"))
                    post.return_value.__exit__.assert_called_once()
        with patch.object(guard.requests, "post") as post:
            self.upstream(post, [b'{"response":"valid"}'])
            with patch.object(guard.time, "monotonic", side_effect=[0, guard.MAX_UPSTREAM_SECONDS + 1]):
                self.assertIsNone(guard._ollama_summarize("demo"))

    def test_invalid_configured_origin_rejected(self):
        for origin in ("file:///tmp/file", "http://user:pass@localhost", "http://localhost/path",
                       "http://localhost?secret=x", "http://localhost:bad"):
            with patch.object(guard, "OLLAMA_HOST", origin), patch.object(guard.requests, "post") as post:
                self.assertIsNone(guard._ollama_summarize("demo"))
                post.assert_not_called()

    def test_database_error_logs_are_sanitized(self):
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value.execute.side_effect = RuntimeError("sensitive SQL detail")
        with patch.object(guard, "_get_db", return_value=conn):
            with patch.object(guard, "WAREHOUSE_MODE", "postgres"):
                with patch.object(guard, "_ollama_summarize", return_value=None):
                    with self.assertLogs(guard.logger, level="WARNING") as logs:
                        result = guard._summarize(guard.SummarizeRequest(log_data="demo", incident_id=1))
        self.assertEqual(result.model_used, "stub")
        self.assertNotIn("sensitive SQL detail", " ".join(logs.output))
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
