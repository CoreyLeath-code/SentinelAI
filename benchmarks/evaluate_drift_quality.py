"""Synthetic held-out histogram evaluation; not production ground truth."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess

from run_benchmark import score

SEEDS = (20261209, 20261210, 20261211)
BINS = 16
SAMPLES = (128, 1024)
REPEATS = 20
FAMILIES = ("stable", "weak_location", "strong_location", "spread", "sparse_support")


def probabilities(family):
    base = [math.exp(-((i - 6) / 2.5) ** 2 / 2) for i in range(BINS)]
    if family == "stable":
        actual = base[:]
    elif family == "weak_location":
        actual = [math.exp(-((i - 6.25) / 2.5) ** 2 / 2) for i in range(BINS)]
    elif family == "strong_location":
        actual = [math.exp(-((i - 10) / 2.5) ** 2 / 2) for i in range(BINS)]
    elif family == "spread":
        actual = [math.exp(-((i - 6) / 4.5) ** 2 / 2) for i in range(BINS)]
    elif family == "sparse_support":
        base = [1 if i < 4 else 0 for i in range(BINS)]
        actual = [1 if i >= 12 else 0 for i in range(BINS)]
    else:
        raise ValueError("unknown family")
    return base, actual


def histogram(rng, weights, size):
    counts = [0] * len(weights)
    for index in rng.choices(range(len(weights)), weights=weights, k=size):
        counts[index] += 1
    return counts


def cases():
    for seed in SEEDS:
        rng = random.Random(seed)
        for family in FAMILIES:
            expected, actual = probabilities(family)
            for size in SAMPLES:
                for repeat in range(REPEATS):
                    # Independent samples even for the no-shift control.
                    yield (seed, family, size, repeat, family != "stable",
                           histogram(rng, expected, size), histogram(rng, actual, size))


def wilson(successes, total):
    if total == 0:
        return None
    z = 1.959963984540054
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, center - half), min(1.0, center + half)]


def metrics(rows):
    tp = sum(row["label"] and row["predicted"] for row in rows)
    tn = sum(not row["label"] and not row["predicted"] for row in rows)
    fp = sum(not row["label"] and row["predicted"] for row in rows)
    fn = sum(row["label"] and not row["predicted"] for row in rows)

    def ratio(n, d):
        return n / d if d else None

    return {
        "count": len(rows), "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
        "false_negative_rate": ratio(fn, fn + tp),
        "recall_wilson_95": wilson(tp, tp + fn),
        "false_positive_rate_wilson_95": wilson(fp, fp + tn),
    }


def evaluate(binary):
    env = dict(os.environ, DRIFT_PSI_THRESHOLD="0.2", DRIFT_KS_THRESHOLD="0.1")
    rows = []
    for seed, family, size, repeat, label, expected, actual in cases():
        payload = {"expected": expected, "actual": actual}
        native = subprocess.run([str(binary)], input=json.dumps(payload), text=True,
                                capture_output=True, timeout=5, check=True, env=env)
        observed = json.loads(native.stdout)
        psi, ks, predicted = score(expected, actual)
        parity = all((
            observed["contract_version"] == 2,
            observed["drift_detected"] is predicted,
            math.isclose(observed["psi"], psi, abs_tol=1e-9, rel_tol=1e-9),
            math.isclose(observed["ks_stat"], ks, abs_tol=1e-9, rel_tol=1e-9),
        ))
        rows.append({
            "seed": seed, "family": family, "sample_size_per_window": size,
            "repeat": repeat, "label": label, "predicted": observed["drift_detected"],
            "psi": observed["psi"], "ks": observed["ks_stat"],
            "zero_bins": expected.count(0) + actual.count(0), "native_reference_parity": parity,
            "expected": expected, "actual": actual,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    rows = evaluate(binary)
    groups = []
    for family in FAMILIES:
        for size in SAMPLES:
            group = [row for row in rows if row["family"] == family and row["sample_size_per_window"] == size]
            groups.append({"family": family, "sample_size_per_window": size, **metrics(group)})
    failures = []
    if len(rows) != len(SEEDS) * len(FAMILIES) * len(SAMPLES) * REPEATS:
        failures.append("incomplete evaluation")
    if not all(row["native_reference_parity"] for row in rows):
        failures.append("native/reference disagreement")
    if any(not row["predicted"] for row in rows if row["family"] == "sparse_support"):
        failures.append("disjoint support positive control missed")
    summary = {
        "schema_version": 1, "scope": "synthetic sampled distributions only",
        "commit_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "seeds": list(SEEDS), "bins": BINS, "samples_per_window": list(SAMPLES),
        "thresholds": {"psi": 0.2, "ks": 0.1}, "overall": metrics(rows),
        "groups": groups, "parity_mismatches": sum(not row["native_reference_parity"] for row in rows),
        "cases_with_zero_bins": sum(row["zero_bins"] > 0 for row in rows),
        "failures": failures,
    }
    args.output.write_text(json.dumps({"summary": summary, "cases": rows}, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if failures:
        raise SystemExit("drift quality contract failed")


if __name__ == "__main__":
    main()
