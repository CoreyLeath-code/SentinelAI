"""Measure native C++ CLI wall latency, including process launch and JSON I/O."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import resource
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def percentile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def make_cases(bins, seed, count):
    rng = random.Random(seed)
    cases = []
    for index in range(count):
        expected = [rng.randint(1, 100) for _ in range(bins)]
        actual = expected.copy()
        shifted = index % 2 == 1
        if shifted:
            expected = [1] + [0] * (bins - 1)
            actual = [0] * (bins - 1) + [1]
        cases.append((json.dumps({"expected": expected, "actual": actual}), shifted))
    return cases


def evaluate(binary, case, env):
    payload, shifted = case
    started = time.perf_counter_ns()
    try:
        proc = subprocess.run([str(binary)], input=payload, text=True,
                              capture_output=True, timeout=5, check=True, env=env)
        score = json.loads(proc.stdout)
        valid = all((
            score["contract_version"] == 2,
            score["drift_detected"] is shifted,
            math.isfinite(score["psi"]) and score["psi"] >= 0,
            0 <= score["ks_stat"] <= 1,
        ))
        if not valid:
            return None
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError):
        return None
    return (time.perf_counter_ns() - started) / 1e6


def scenario(binary, bins, workers, iterations, seed, env):
    cases = make_cases(bins, seed, iterations)
    for case in cases[:min(10, iterations)]:
        if evaluate(binary, case, env) is None:
            raise RuntimeError("native warm-up contract failed")
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        samples = list(pool.map(lambda case: evaluate(binary, case, env), cases))
    elapsed = time.perf_counter() - start
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    successful = [sample for sample in samples if sample is not None]
    return {
        "bins": bins, "concurrency": workers, "attempts": iterations,
        "successes": len(successful), "errors": iterations - len(successful),
        "elapsed_seconds": elapsed,
        "throughput_successes_s": len(successful) / elapsed,
        "latency_ms": {name: percentile(successful, fraction) if successful else None
                       for name, fraction in (("p50", .5), ("p95", .95), ("p99", .99))},
        "child_cpu_seconds": sum((
            after.ru_utime - before.ru_utime,
            after.ru_stime - before.ru_stime,
        )),
        "child_peak_rss_kib_cumulative": after.ru_maxrss,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--iterations", type=int, default=200)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if platform.system() != "Linux":
        parser.error("Linux required for consistent child RSS units")
    if not 20 <= args.iterations <= 2000:
        parser.error("iterations must be between 20 and 2000 per scenario")
    binary = args.binary.resolve(strict=True)
    env = dict(os.environ, DRIFT_PSI_THRESHOLD="0.2", DRIFT_KS_THRESHOLD="0.1")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                     text=True).strip()
    result = {
        "schema_version": 1, "contract_version": 2, "commit_sha": commit,
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "scope": "native CLI including process startup and JSON; closed-loop concurrency",
        "environment": {"platform": platform.platform(), "machine": platform.machine(),
                        "logical_cpus": os.cpu_count(), "python": platform.python_version()},
        "seed": 20261208,
        "scenarios": [scenario(binary, bins, workers, args.iterations, 20261208, env)
                      for bins in (32, 4096) for workers in (1, 4, 16)],
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if any(item["errors"] for item in result["scenarios"]):
        raise SystemExit("native benchmark contract failures")


if __name__ == "__main__":
    main()
