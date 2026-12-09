"""Synthetic local-only ingestion soak; requires an isolated Compose project."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import threading
import time
import uuid

from run_ingestion_load import request, persisted_ids
from run_native_benchmark import percentile

COMPOSE = ["docker", "compose", "-f", "docker-compose.yml",
           "-f", "docker-compose.database-roles.yml"]
SERVICES = ["postgres", "ingestion-service", "ingestion-load-balancer"]
MAX_IN_FLIGHT = 32
SAMPLE_SECONDS = 5


def command(args):
    return subprocess.check_output(args, text=True, timeout=20)


def containers():
    ids = command(COMPOSE + ["ps", "-q", *SERVICES]).splitlines()
    if len(set(ids)) != 5 or len(ids) != 5:
        raise RuntimeError("expected one warehouse, one gateway and three replicas")
    return sorted(ids)


def inventory(ids):
    raw = command(["docker", "inspect", "--format",
                   "{{.Id}} {{.RestartCount}} {{.State.Running}}", *ids])
    result = {}
    for row in raw.splitlines():
        identity, restarts, running = row.split()
        if running != "true":
            raise RuntimeError("container not running")
        result[identity] = int(restarts)
    if set(result) != set(ids):
        raise RuntimeError("container inventory changed")
    return result


def memory_bytes(raw):
    number, unit = raw.split("/")[0].strip().split() if " " in raw.split("/")[0].strip() else ("", "")
    if not number:
        # Docker emits values such as 18.2MiB without a space.
        value = raw.split("/")[0].strip()
        index = next((i for i, ch in enumerate(value) if ch.isalpha()), len(value))
        number, unit = value[:index], value[index:]
    factors = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3,
               "TiB": 1024**4, "kB": 1000, "MB": 1000**2, "GB": 1000**3}
    size = float(number) * factors[unit]
    if not math.isfinite(size) or size < 0:
        raise ValueError("invalid memory sample")
    return round(size)


def sample(ids, started):
    raw = command(["docker", "stats", "--no-stream", "--no-trunc",
                   "--format", "{{json .}}", *ids])
    rows = []
    for line in raw.splitlines():
        row = json.loads(line)
        cpu = float(row["CPUPerc"].rstrip("%"))
        if not math.isfinite(cpu) or cpu < 0:
            raise ValueError("invalid CPU sample")
        rows.append({"id": row["ID"], "name": row["Name"], "cpu_percent": cpu,
                     "memory_bytes": memory_bytes(row["MemUsage"]),
                     "memory_usage_raw": row["MemUsage"]})
    if sorted(row["id"] for row in rows) != ids:
        raise RuntimeError("resource sampling missed a container")
    return {"elapsed_seconds": time.monotonic() - started, "containers": rows}


def monitor(ids, started, stop, path, samples, errors):
    try:
        with path.open("w", encoding="utf-8") as handle:
            while not stop.is_set():
                tick = time.monotonic()
                row = sample(ids, started)
                samples.append(row)
                handle.write(json.dumps(row) + "\n")
                handle.flush()
                stop.wait(max(0, SAMPLE_SECONDS - (time.monotonic() - tick)))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        errors.append(type(exc).__name__)


def drive(model, token, duration, rate, started):
    """One scheduled arrival per slot; skip stale slots, never build a backlog."""
    total = duration * rate
    statuses = Counter()
    accepted = set()
    latencies = []
    pending = set()
    missed = 0

    def collect(futures):
        for future in futures:
            identity, code, latency = future.result()
            statuses[str(code)] += 1
            if code == 202:
                accepted.add(identity)
                latencies.append(latency)

    with ThreadPoolExecutor(max_workers=MAX_IN_FLIGHT) as pool:
        for index in range(total):
            due = started + index / rate
            delay = due - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            done = {future for future in pending if future.done()}
            collect(done)
            pending -= done
            if time.monotonic() >= due + 1 / rate or len(pending) >= MAX_IN_FLIGHT:
                missed += 1
                continue
            identity = f"{model}-{index}"
            pending.add(pool.submit(request, identity, model, token))
        remaining = started + duration - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        collect(pending)
    return statuses, accepted, latencies, missed


def resource_summary(samples):
    result = {}
    for entry in samples:
        for row in entry["containers"]:
            item = result.setdefault(row["id"], {
                "name": row["name"], "peak_sampled_cpu_percent": 0,
                "peak_sampled_memory_bytes": 0, "first_memory_bytes": row["memory_bytes"],
                "last_memory_bytes": 0,
            })
            item["peak_sampled_cpu_percent"] = max(item["peak_sampled_cpu_percent"], row["cpu_percent"])
            item["peak_sampled_memory_bytes"] = max(item["peak_sampled_memory_bytes"], row["memory_bytes"])
            item["last_memory_bytes"] = row["memory_bytes"]
    return list(result.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-local-stack", action="store_true")
    parser.add_argument("--full", action="store_true", help="30 minutes at 100 scheduled events/s")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=Path, required=True)
    args = parser.parse_args()
    if not args.disposable_local_stack:
        parser.error("explicit disposable stack approval required")
    if os.environ.get("COMPOSE_PROJECT_NAME") != "sentinel-load-ci":
        parser.error("requires dedicated sentinel-load-ci project")
    token = os.environ["INGESTION_BEARER_TOKEN"]
    if not token:
        parser.error("authentication required")
    duration, rate = (1800, 100) if args.full else (15, 40)
    model = "load-" + uuid.uuid4().hex
    if request(model + "-unauthorized", model, None)[1] != 401:
        raise RuntimeError("authentication preflight failed")
    ids = containers()
    initial = inventory(ids)
    stop = threading.Event()
    samples, monitor_errors = [], []
    started = time.monotonic()
    worker = threading.Thread(target=monitor, args=(
        ids, started, stop, args.samples, samples, monitor_errors,
    ))
    worker.start()
    try:
        statuses, accepted, latencies, missed = drive(model, token, duration, rate, started)
        elapsed = time.monotonic() - started
    finally:
        stop.set()
        worker.join()
    rows = persisted_ids(model)
    final = inventory(containers())
    scheduled = duration * rate
    missing = len(accepted - set(rows))
    unexpected = len(set(rows) - accepted)
    duplicates = len(rows) - len(set(rows))
    failure_fraction = (scheduled - len(accepted)) / scheduled
    latency = {name: percentile(latencies, quantile) if latencies else None
               for name, quantile in (("p50", .5), ("p95", .95), ("p99", .99))}
    times = [0] + [entry["elapsed_seconds"] for entry in samples] + [elapsed]
    max_gap = max(b - a for a, b in zip(times, times[1:]))
    failures = []
    if missing or unexpected or duplicates:
        failures.append("warehouse reconciliation")
    if initial != final:
        failures.append("container identity or restart count changed")
    if sum(statuses.values()) + missed != scheduled:
        failures.append("arrival accounting")
    if monitor_errors or len(samples) < 2 or max_gap > 15:
        failures.append("incomplete resource monitoring")
    if elapsed < duration:
        failures.append("duration not completed")
    if args.full:
        if failure_fraction >= 0.001 or latency["p95"] is None or latency["p95"] > 200:
            failures.append("full soak acceptance targets")
    elif set(statuses) != {"202"} or missed > scheduled * 0.01:
        failures.append("short soak contract")
    result = {
        "schema_version": 1, "mode": "full" if args.full else "short",
        "commit_sha": command(["git", "rev-parse", "HEAD"]).strip(),
        "environment": {"platform": platform.platform(), "logical_cpus": os.cpu_count(),
                        "python": platform.python_version()},
        "duration_target_seconds": duration, "elapsed_seconds_including_drain": elapsed,
        "scheduled_rate_rps": rate, "scheduled": scheduled, "missed_arrivals": missed,
        "status_counts": dict(statuses), "accepted_unique": len(accepted),
        "accepted_per_second": len(accepted) / elapsed, "failure_fraction": failure_fraction,
        "accepted_latency_ms": latency, "persisted_rows": len(rows),
        "missing_accepted": missing, "unexpected_rows": unexpected, "duplicate_rows": duplicates,
        "container_restarts_unchanged": initial == final, "resource_sample_count": len(samples),
        "max_sample_gap_seconds": max_gap, "monitor_errors": monitor_errors,
        "resources": resource_summary(samples), "failures": failures,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if failures:
        raise SystemExit("soak acceptance failed")


if __name__ == "__main__":
    main()
