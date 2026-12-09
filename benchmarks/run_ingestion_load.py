"""Bounded synthetic HTTP load against an isolated local Compose stack only."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import platform
import subprocess
import time
import uuid

from run_native_benchmark import percentile

HOST = "127.0.0.1"
PORT = 8080


def request(event_id, model_id, token):
    payload = json.dumps({"event_id": event_id, "model_id": model_id,
                          "model_version": "v1", "latency_ms": 10, "status": "ok"})
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    started = time.perf_counter()
    connection = http.client.HTTPConnection(HOST, PORT, timeout=10)
    try:
        connection.request("POST", "/log", payload, headers)
        with connection.getresponse() as response:
            body = response.read(65537)
            code = response.status
        if code == 202:
            if len(body) > 65536 or json.loads(body) != {
                "status": "accepted", "event_id": event_id,
            }:
                code = "invalid_ack"
    except (OSError, http.client.HTTPException, ValueError):
        code = "client_error"
    finally:
        connection.close()
    return event_id, code, (time.perf_counter() - started) * 1000


def phase(name, model_id, token, count, concurrency, paced=False):
    ids = [f"{model_id}-{name}-{i}" for i in range(count)]
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        def send(identity):
            return request(identity, model_id, token)

        if paced:
            results = []
            # No unbounded queue or catch-up burst when the service is slow.
            for offset in range(0, count, 4):
                tick = time.perf_counter()
                results.extend(pool.map(send, ids[offset:offset + 4]))
                time.sleep(max(0, 0.1 - (time.perf_counter() - tick)))
        else:
            results = list(pool.map(send, ids))
    elapsed = time.perf_counter() - started
    codes = Counter(str(code) for _, code, _ in results)
    accepted = {identity for identity, code, _ in results if code == 202}
    latencies = [ms for _, code, ms in results if code == 202]
    return {
        "phase": name, "attempts": count, "concurrency": concurrency,
        "offered_rate_ceiling_rps": 40 if paced else None,
        "status_counts": dict(codes), "elapsed_seconds": elapsed,
        "attempts_per_second": count / elapsed,
        "accepted_per_second": len(accepted) / elapsed,
        "accepted_latency_ms": {
            key: percentile(latencies, p) if latencies else None
            for key, p in (("p50", .5), ("p95", .95), ("p99", .99))
        },
    }, accepted


def persisted_ids(model_id):
    # model_id is generated internally from a UUID, not caller input.
    if not model_id.startswith("load-") or not model_id[5:].isalnum():
        raise ValueError("invalid synthetic model identifier")
    query = ("SELECT event_id FROM public.inference_logs "
             f"WHERE model_id = '{model_id}' ORDER BY event_id")
    raw = subprocess.check_output([
        "docker", "compose", "-f", "docker-compose.yml",
        "-f", "docker-compose.database-roles.yml", "exec", "-T", "postgres",
        "psql", "-X", "-U", "sentinel", "-d", "sentinel", "-At",
        "-v", "ON_ERROR_STOP=1", "-c", query,
    ], text=True, timeout=30)
    return raw.splitlines()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-local-stack", action="store_true")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.disposable_local_stack:
        parser.error("explicit disposable local stack approval required")
    token = os.environ["INGESTION_BEARER_TOKEN"]
    if not token:
        parser.error("authentication token required")
    model_id = "load-" + uuid.uuid4().hex
    unauthorized = request(model_id + "-unauthorized", model_id, None)[1]
    if unauthorized != 401:
        raise RuntimeError("expected authentication denial before load")
    summaries = []
    accepted = set()
    failures = []
    for name, count, concurrency, paced in (
        ("baseline", 200, 4, True),
        ("stress", 1200, 32, False),
        ("recovery", 80, 4, True),
    ):
        if name == "recovery":
            time.sleep(3)
        summary, ids = phase(name, model_id, token, count, concurrency, paced)
        summaries.append(summary)
        accepted.update(ids)
        allowed = {"202", "429"} if name == "stress" else {"202"}
        if set(summary["status_counts"]) - allowed or not ids:
            failures.append(name + " unexpected response or no accepted events")
    # Retry an acknowledged event with the same payload: it must not add a row.
    replay = request(sorted(accepted)[0], model_id, token)[1] if accepted else None
    if replay != 202:
        failures.append("identical retry not acknowledged")
    rows = persisted_ids(model_id)
    missing = accepted - set(rows)
    unexpected = set(rows) - accepted
    duplicates = len(rows) - len(set(rows))
    if missing or unexpected or duplicates:
        failures.append("warehouse reconciliation failed")
    result = {
        "schema_version": 1,
        "commit_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "scope": "local NGINX + three Go replicas + PostgreSQL; synthetic data",
        "environment": {"platform": platform.platform(), "cpu_count": os.cpu_count(),
                        "python": platform.python_version()},
        "scenarios": summaries,
        "auth_denial_status": unauthorized, "retry_status": replay,
        "accepted_unique": len(accepted), "persisted_rows": len(rows),
        "missing_accepted": len(missing), "unexpected_rows": len(unexpected),
        "duplicate_rows": duplicates,
        "stress_throttling_observed": "429" in summaries[1]["status_counts"],
        "failures": failures,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if failures:
        raise SystemExit("HTTP ingestion benchmark contract failed")


if __name__ == "__main__":
    main()
