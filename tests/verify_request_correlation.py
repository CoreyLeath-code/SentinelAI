"""Disposable TLS gateway contract: response ID matches both structured logs."""
import json
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request

COMPOSE = ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.api-tls.yml"]
FORGED = "ci-caller-forged-identity"
PRIVATE = "ci-private-query-marker"


def request(port, path, method="POST"):
    req = urllib.request.Request(
        f"https://localhost:{port}{path}?private={PRIVATE}",
        data=b'{"private":"ci-private-body-marker"}' if method == "POST" else None,
        headers={"X-Request-ID": FORGED, "Authorization": "Bearer ci-private-credential-marker"},
        method=method,
    )
    context = ssl.create_default_context(cafile="nginx/api-tls/tls.crt")
    try:
        response = urllib.request.urlopen(req, context=context, timeout=10)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        ids = response.headers.get_all("X-Request-ID")
        assert ids and len(ids) == 1, "expected one response request ID"
        identity = ids[0]
        assert re.fullmatch(r"[0-9a-f]{32}", identity), "invalid request ID"
        return response.status, identity


def records(service):
    output = subprocess.check_output(COMPOSE + ["logs", "--no-color", "--no-log-prefix", service],
                                     stderr=subprocess.STDOUT, text=True, timeout=15)
    for line in output.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("event") in ("operation_completed", "gateway_completed"):
            assert not any(marker in line for marker in (FORGED, PRIVATE, "ci-private-body-marker",
                                                         "ci-private-credential-marker")), "private field in structured log"
            yield record


def find(service, identity, event):
    for _ in range(15):
        matching = [
            record for record in records(service)
            if record.get("request_id") == identity and record.get("event") == event
        ]
        if matching:
            assert len(matching) == 1, "duplicate structured completion"
            return matching[0]
        time.sleep(1)
    raise AssertionError("missing correlated completion in " + service)


def main():
    seen = set()
    for port, path, operation, app, gateway in (
        (8080, "/log", "log", "ingestion-service", "ingestion-load-balancer"),
        (7070, "/drift", "drift", "drift-engine", "ai-api-gateway"),
        (8000, "/summarize", "summarize", "llm-guard", "ai-api-gateway"),
    ):
        for _ in range(2):
            status, identity = request(port, path)
            assert status == 401 and identity not in seen
            seen.add(identity)
            backend = find(app, identity, "operation_completed")
            edge = find(gateway, identity, "gateway_completed")
            assert backend["service"] == app and backend["operation"] == operation
            assert backend["status"] == edge["status"] == 401
            assert backend["completed"] is True and backend["duration_ms"] >= 0
            assert edge["operation"] == operation and edge["duration_seconds"] >= 0
        status, identity = request(port, "/ci-private-query-marker", method="GET")
        assert status == 404 and identity not in seen
        seen.add(identity)
        assert find(gateway, identity, "gateway_completed")["operation"] == "other"
    print("Verified six gateway-to-service request correlations and three gateway-only rejections")


if __name__ == "__main__":
    main()
