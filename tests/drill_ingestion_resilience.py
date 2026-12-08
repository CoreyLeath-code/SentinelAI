"""Disposable CI-only replica and warehouse failure drill."""
import concurrent.futures
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

COMPOSE = ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.database-roles.yml"]
BASE = "http://127.0.0.1:8080"
TOKEN = os.environ["INGESTION_BEARER_TOKEN"]


def compose(*args):
    return subprocess.check_output(COMPOSE + list(args), text=True).strip()


def send(event_id, latency=42):
    payload = json.dumps({"model_id": "resilience-ci", "event_id": event_id, "latency_ms": latency}).encode()
    request = urllib.request.Request(BASE + "/log", data=payload, headers={
        "Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=18) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except (urllib.error.URLError, TimeoutError):
        return 0, {}


def accept(event_id):
    for _ in range(20):
        status, body = send(event_id)
        if status == 202:
            assert body["event_id"] == event_id, body
            return
        assert status in (0, 502, 503, 504), (event_id, status)
        time.sleep(1)
    raise AssertionError("event never accepted: " + event_id)


def ready():
    for _ in range(45):
        try:
            with urllib.request.urlopen(BASE + "/ready", timeout=6) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(2)
    raise AssertionError("gateway did not recover")


def sql(query):
    return compose("exec", "-T", "postgres", "psql", "-X", "-U", "sentinel", "-d", "sentinel",
                   "-v", "ON_ERROR_STOP=1", "-Atc", query)


def assert_warehouse_metric(expected):
    replicas = compose("ps", "-q", "ingestion-service").splitlines()
    assert replicas, "no running ingestion replica"
    for replica in replicas:
        metrics = subprocess.check_output(
            ["docker", "exec", replica, "wget", "-T", "8", "-qO-", "http://127.0.0.1:8080/metrics"],
            text=True, timeout=12,
        )
        assert f"sentinel_ingestion_warehouse_ready {expected}" in metrics.splitlines(), expected


def main():
    ready()
    assert_warehouse_metric(1)
    ids = [f"resilience-ci-{i:03d}" for i in range(24)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(accept, ids[:12]))
    replicas = compose("ps", "-q", "ingestion-service").splitlines()
    assert len(replicas) == 3, replicas
    # Abrupt process death, not graceful shutdown. Disable restart only on
    # the disposable victim so two replicas remain throughout this step.
    victim = replicas[0]
    subprocess.run(["docker", "update", "--restart=no", victim], check=True)
    subprocess.run(["docker", "kill", victim], check=True)
    assert len(compose("ps", "-q", "ingestion-service").splitlines()) == 2
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(accept, ids))
    for _ in range(20):
        status, _ = send(ids[0], latency=43)
        if status == 409:
            break
        assert status in (0, 502, 503, 504), status
        time.sleep(1)
    else:
        raise AssertionError("conflicting payload was not rejected")
    print("Replica loss and concurrent retry contract passed", flush=True)

    compose("stop", "postgres")
    status, _ = send("resilience-ci-outage")
    assert status in (502, 503, 504), status
    assert_warehouse_metric(0)
    compose("start", "postgres")
    ready()
    assert_warehouse_metric(1)
    print("Warehouse readiness metric verified healthy, unavailable, recovered", flush=True)
    assert sql("SELECT count(*) FROM public.inference_logs WHERE event_id='resilience-ci-outage'") == "0"
    accept("resilience-ci-outage")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(accept, ids))
    expected = sorted(ids + ["resilience-ci-outage"])
    primary = sql("SELECT event_id FROM public.inference_logs ORDER BY event_id").splitlines()
    queued = sql("SELECT event_id FROM public.firehose_outbox ORDER BY event_id").splitlines()
    assert primary == expected, primary
    assert queued == expected, queued
    assert sql("SELECT ledger_consistent FROM public.firehose_outbox_health()") == "t"
    assert sql("SELECT count(*) FROM public.firehose_outbox WHERE convert_from(payload,'UTF8')::jsonb->>'event_id'=event_id") == "25"
    print("Warehouse recovery: 25 unique primary records and 25 matching durable payloads", flush=True)


if __name__ == "__main__":
    main()
