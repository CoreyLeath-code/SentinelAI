"""Smoke-test real private API endpoints through disposable kubectl port forwards."""
import http.client
import json
import re
import subprocess
import sys
import time
from pathlib import Path


def request(port, path, payload=None, token=None):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = "application/json"
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request("POST" if payload is not None else "GET", path,
                           json.dumps(payload) if payload is not None else None, headers)
        with connection.getresponse() as response:
            return response.status, response.getheader("X-Request-ID"), response.read()
    finally:
        connection.close()


def smoke(directory, phase):
    for port in (18080, 17070, 18000):
        for _ in range(40):
            try:
                if request(port, "/health")[0] == 200:
                    break
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.5)
        else:
            raise AssertionError("port-forward or service unavailable")
    tokens = {name: (directory / (name + ".token")).read_text() for name in ("ingestion", "drift", "guard")}
    for port, path in ((18080, "/log"), (17070, "/drift"), (18000, "/summarize")):
        assert request(port, path, {})[0] == 401

    def post(port, path, payload, token, expected):
        status, identity, body = request(port, path, payload, token)
        assert status == expected, (path, status, expected)
        assert identity and re.fullmatch("[0-9a-f]{32}", identity)
        return body

    event_id = "kube-ci-" + phase
    payload = {"event_id": event_id, "model_id": "kube-ci", "model_version": "v1",
               "latency_ms": 5, "tokens_in": 2, "tokens_out": 3, "status": "ok"}
    post(18080, "/log", payload, tokens["ingestion"], 202)
    post(18080, "/log", payload, tokens["ingestion"], 202)
    drift = {
        "model_id": "kube-ci", "feature_name": "latency", "expected": [0.5, 0.5],
        "actual": [0.65, 0.35],
        "persistence": {
            "event_id": event_id, "model_version": "v1", "baseline_version": "b1",
            "bin_schema_version": "bins1", "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2026-01-01T01:00:00Z",
        },
    }
    for _ in range(2):
        result = json.loads(post(17070, "/drift", drift, tokens["drift"], 200))
        assert result["persisted_event_id"] == event_id and result["drift_detected"] is True
    incident_id = int(subprocess.check_output([
        "docker", "exec", "sentinel-rollout-postgres", "psql", "-X", "-U", "sentinel",
        "-d", "sentinel", "-Atc", "SELECT id FROM public.incidents WHERE model_id='kube-ci'"
    ], text=True, timeout=10).strip())
    summary_payload = {
        "incident_id": incident_id, "log_data": "synthetic operational event", "persist": True,
    }
    summary = json.loads(post(18000, "/summarize", summary_payload, tokens["guard"], 200))
    assert summary["model_used"] == "stub" and summary["incident_id"] == incident_id
    print("Verified authenticated operation contracts:", phase)


if __name__ == "__main__":
    smoke(Path(sys.argv[1]), sys.argv[2])
