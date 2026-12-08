"""End-to-end operational acceptance drill; disposable CI warehouse only."""
import http.client
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import psycopg2
import uvicorn
import server
from incident_notifications import ReceiptServer, deliver_one, query

HOST = "127.0.0.1"


def request_http(port, path, payload=None, token=None):
    connection = http.client.HTTPConnection(HOST, port, timeout=15)
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = "application/json"
    try:
        connection.request("POST" if payload is not None else "GET", path,
                           json.dumps(payload) if payload is not None else None, headers)
        with connection.getresponse() as response:
            return response.status, response.read().decode()
    finally:
        connection.close()


def wait_for(predicate, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.25)
    raise AssertionError("operational recovery deadline exceeded")


def compose(*args):
    subprocess.run(["docker", "compose", *args], check=True, timeout=90)


def run_drill(binary):
    owner = os.environ["TEST_DRIFT_OWNER_URL"]
    operator = os.environ["TEST_INCIDENT_OPERATOR_URL"]
    worker = os.environ["TEST_NOTIFICATION_WORKER_URL"]
    receiver = os.environ["TEST_NOTIFICATION_RECEIVER_URL"]
    token = "d" * 64
    receipt_token = "n" * 64
    env = {
        "DRIFT_AUTH_MODE": "required", "DRIFT_BEARER_TOKEN": token,
        "DRIFT_PERSISTENCE_ENABLED": "true", "DRIFT_DATABASE_URL": os.environ["TEST_DRIFT_DATABASE_URL"],
        "DRIFT_PSI_THRESHOLD": "0.2", "DRIFT_KS_THRESHOLD": "0.1",
    }

    def event(identity, actual):
        return {
            "model_id": "operational-drill", "feature_name": "latency",
            "expected": [0.5, 0.5], "actual": actual,
            "persistence": {
                "event_id": identity, "model_version": "v1", "baseline_version": "b1",
                "bin_schema_version": "bins1", "window_start": "2026-01-01T00:00:00Z",
                "window_end": "2026-01-01T01:00:00Z",
            },
        }

    with patch.dict(os.environ, env), patch.object(server, "BINARY", binary):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((HOST, 0))
            sock.listen(128)
            port = sock.getsockname()[1]
            api = uvicorn.Server(uvicorn.Config(server.app, log_level="warning", access_log=False, lifespan="off"))
            api_thread = threading.Thread(target=api.run, kwargs={"sockets": [sock]}, daemon=True)
            api_thread.start()
            try:
                wait_for(lambda: api.started)
                with ReceiptServer((HOST, 0), receiver, receipt_token) as receipt:
                    receipt_port = receipt.server_address[1]
                    receipt_thread = threading.Thread(target=receipt.serve_forever, daemon=True)
                    receipt_thread.start()
                    try:
                        def send(payload, expected=200):
                            status, raw = request_http(port, "/drift", payload, token)
                            assert status == expected, (status, expected)
                            body = json.loads(raw)
                            if expected == 200:
                                assert body["persisted_event_id"] == payload["persistence"]["event_id"]
                                assert body["drift_detected"] is True
                            return body

                        def health():
                            status, body = request_http(receipt_port, "/metrics")
                            assert status == 200
                            return dict(line.split() for line in body.splitlines())

                        def deliver():
                            return deliver_one(worker, HOST, receipt_port, receipt_token)

                        def pending():
                            return query(operator, "SELECT pending FROM public.incident_notification_health()", ())[0]

                        def drain():
                            wait_for(lambda: deliver() == "delivered")
                            assert pending() == 0

                        first = event("operational-drill-1", [0.65, 0.35])
                        send(first)
                        incident = query(operator, """
                            SELECT id,severity,detection_count FROM public.incidents
                            WHERE model_id='operational-drill'
                        """, ())
                        assert incident[1:] == ("medium", 1)
                        identity = incident[0]
                        assert pending() == 1
                        assert health()["sentinel_incident_notification_pending"] == "1"
                        assert query(operator, "SELECT public.resolve_drift_incident(%s,1)", (identity,))[0] == "acknowledgment_required"
                        print("DIAGNOSIS: native HTTP drift detection persisted an open incident and notification intent", flush=True)

                        # Fail only the receiver dependency; worker can persist its retry.
                        receipt.dsn = "postgresql://127.0.0.1:1/unavailable"
                        assert deliver() == "retry"
                        assert health() == {"sentinel_incident_notification_snapshot_ok": "0"}
                        assert pending() == 1
                        assert query(owner, "SELECT count(*) FROM public.incident_notification_receipts", ())[0] == 0
                        assert query(owner, "SELECT attempts FROM public.incident_notification_outbox", ())[0] == 1
                        print("DIAGNOSIS: receipt dependency unavailable; intent retained and retry recorded", flush=True)
                        receipt.dsn = receiver
                        drain()
                        assert query(owner, "SELECT attempts FROM public.incident_notification_outbox", ())[0] == 2
                        print("RECOVERY: natural retry delivered durable receipt without changing lease timestamps", flush=True)

                        assert query(operator, "SELECT public.acknowledge_drift_incident(%s)", (identity,))[0] == "acknowledged"
                        drain()
                        second = event("operational-drill-2", [1, 0])
                        send(second)
                        send(second)
                        assert pending() == 1
                        assert query(operator, "SELECT severity,detection_count FROM public.incidents WHERE id=%s", (identity,)) == ("critical", 2)
                        assert query(operator, "SELECT public.resolve_drift_incident(%s,1)", (identity,))[0] == "stale_review"
                        drain()

                        # Stop the real disposable PostgreSQL container while the incident is open.
                        third = event("operational-drill-3", [0.85, 0.15])
                        outage_started = time.monotonic()
                        compose("stop", "postgres")
                        try:
                            body = send(third, 503)
                            assert body["detail"] == "drift persistence unavailable"
                            assert health() == {"sentinel_incident_notification_snapshot_ok": "0"}
                            try:
                                deliver()
                            except psycopg2.Error:
                                pass
                            else:
                                raise AssertionError("worker should fail closed while warehouse is unavailable")
                            print("DIAGNOSIS: actual PostgreSQL outage rejected persistence and invalidated queue snapshot", flush=True)
                        finally:
                            compose("up", "-d", "--wait", "postgres")

                        assert query(owner, "SELECT count(*) FROM public.drift_scores WHERE event_id=%s", ("operational-drill-3",))[0] == 0
                        send(third)
                        assert query(operator, "SELECT detection_count FROM public.incidents WHERE id=%s", (identity,))[0] == 3
                        assert query(operator, "SELECT public.resolve_drift_incident(%s,2)", (identity,))[0] == "stale_review"
                        assert query(operator, "SELECT public.resolve_drift_incident(%s,3)", (identity,))[0] == "resolved"
                        drain()
                        elapsed = round(time.monotonic() - outage_started, 3)
                        assert query(operator, "SELECT resolved,detection_count FROM public.incidents WHERE id=%s", (identity,)) == (True, 3)
                        assert query(owner, "SELECT count(*) FROM public.drift_scores WHERE model_id='operational-drill'", ())[0] == 3
                        assert query(owner, "SELECT count(*) FROM public.drift_incident_events WHERE incident_id=%s", (identity,))[0] == 3
                        assert query(owner, """
                            SELECT array_agg(a.action ORDER BY a.id),count(r.audit_id),count(q.delivered_at)
                            FROM public.incident_lifecycle_audit a
                            JOIN public.incident_notification_outbox q ON q.audit_id=a.id
                            LEFT JOIN public.incident_notification_receipts r ON r.audit_id=a.id
                            WHERE a.incident_id=%s
                        """, (identity,)) == (["opened", "acknowledged", "escalated", "resolved"], 4, 4)
                        assert query(operator, "SELECT ledger_consistent FROM public.incident_notification_health()", ())[0]
                        assert health()["sentinel_incident_notification_pending"] == "0"
                        assert health()["sentinel_incident_notification_snapshot_ok"] == "1"
                        assert deliver() == "idle"
                        print("RECOVERY: warehouse restored; retry persisted once and operator resolved current review", flush=True)
                        print(json.dumps({"result": "passed", "unique_drift_events": 3, "incidents": 1,
                                          "durable_lifecycle_receipts": 4, "pending": 0,
                                          "warehouse_stop_to_resolution_seconds": elapsed}), flush=True)
                    finally:
                        receipt.shutdown()
                        receipt_thread.join(5)
            finally:
                api.should_exit = True
                api_thread.join(10)
                assert not api_thread.is_alive(), "API did not stop"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        binary = str(Path(directory) / "drift_engine")
        subprocess.run(["g++", "-std=c++17", "-O2", "drift-engine/drift_engine.cpp", "-o", binary],
                       check=True, timeout=90)
        run_drill(binary)
