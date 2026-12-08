"""Validate provisioned Grafana dashboard and query its real Prometheus datasource."""
import base64
import http.client
import json
import os
import time
import unittest
import urllib.parse
from pathlib import Path

UID = "sentinel-reliability-v1"
SOURCE = Path("monitoring/grafana/provisioning/dashboards/reliability.json")


def get(path, authenticated=True):
    headers = {}
    if authenticated:
        credential = "admin:" + os.environ["GF_ADMIN_PASSWORD"]
        headers["Authorization"] = "Basic " + base64.b64encode(credential.encode()).decode()
    # Fixed loopback origin, origin-form paths only, no automatic redirects.
    parsed = urllib.parse.urlsplit(path)
    if parsed.scheme or parsed.netloc or parsed.fragment or not path.startswith("/") or path.startswith("//"):
        raise ValueError("expected a local API path")
    connection = http.client.HTTPConnection("127.0.0.1", 3000, timeout=15)
    try:
        connection.request("GET", path, headers=headers)
        with connection.getresponse() as response:
            if response.status != 200:
                raise GrafanaResponseError(response.status)
            return json.load(response)
    finally:
        connection.close()


class GrafanaResponseError(Exception):
    def __init__(self, status):
        super().__init__(f"Grafana returned HTTP {status}")
        self.status = status


class ReliabilityDashboardContract(unittest.TestCase):
    def test_reject_nonlocal_request_targets(self):
        for path in ("https://example.invalid/api", "file:///etc/passwd", "//example.invalid/api", "relative"):
            with self.assertRaises(ValueError):
                get(path, authenticated=False)

    def test_provisioned_dashboard_and_queries(self):
        for _ in range(60):
            try:
                provisioned = get("/api/dashboards/uid/" + UID)
                break
            except (OSError, http.client.HTTPException, GrafanaResponseError):
                time.sleep(2)
        else:
            self.fail("Grafana dashboard not provisioned")

        with self.assertRaises(GrafanaResponseError) as denied:
            get("/api/dashboards/uid/" + UID, authenticated=False)
        self.assertEqual(denied.exception.status, 401)
        self.assertTrue(provisioned["meta"]["provisioned"])
        dashboard = provisioned["dashboard"]
        self.assertEqual(dashboard["uid"], UID)
        self.assertFalse(dashboard["editable"])
        original = json.loads(SOURCE.read_text())
        panels = [p for p in dashboard["panels"] if p["type"] != "row"]
        expected = [p for p in original["panels"] if p["type"] != "row"]
        self.assertEqual(len(panels), 18)
        self.assertEqual(len({p["id"] for p in dashboard["panels"]}), len(dashboard["panels"]))
        self.assertEqual([p["title"] for p in panels], [p["title"] for p in expected])
        datasource = get("/api/datasources/name/Prometheus")
        self.assertEqual(datasource["type"], "prometheus")
        self.assertEqual(datasource["url"], "http://prometheus:9090")
        self.assertTrue(datasource["readOnly"])
        proxy = "/api/datasources/proxy/uid/" + urllib.parse.quote(datasource["uid"], safe="")
        expected_count = 0
        for panel, source in zip(panels, expected):
            self.assertEqual([t["expr"] for t in panel["targets"]], [t["expr"] for t in source["targets"]])
            for target in panel["targets"]:
                expr = target["expr"]
                result = get(proxy + "/api/v1/query?" + urllib.parse.urlencode({"query": expr}))
                self.assertEqual(result["status"], "success", panel["title"])
                self.assertEqual(result["data"]["resultType"], "vector", panel["title"])
                expected_count += 1
        self.assertEqual(expected_count, 29)

        # Only Grafana and Prometheus run in this disposable stack.
        # Configured unreachable core targets must report down rather than healthy.
        health = 'min by(job) (up{job=~"ingestion-service|ingestion-load-balancer|drift-engine|llm-guard"})'
        for _ in range(30):
            result = get(proxy + "/api/v1/query?" + urllib.parse.urlencode({"query": health}))
            values = {v["metric"]["job"]: float(v["value"][1]) for v in result["data"]["result"]}
            if len(values) == 4:
                break
            time.sleep(2)
        self.assertEqual(values, {job: 0.0 for job in (
            "ingestion-service", "ingestion-load-balancer", "drift-engine", "llm-guard"
        )})
        for panel in panels[:4]:
            result = get(proxy + "/api/v1/query?" + urllib.parse.urlencode({"query": panel["targets"][0]["expr"]}))
            self.assertEqual(result["data"]["result"], [], panel["title"])
        print("Verified 18 provisioned panels, 29 executable queries, unavailable targets, history gates and anonymous denial")


if __name__ == "__main__":
    unittest.main(verbosity=2)
