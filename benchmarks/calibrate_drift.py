"""Offline synthetic calibration study; never modifies production thresholds."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess

from evaluate_drift_quality import FAMILIES, SAMPLES, SEEDS, histogram, metrics, probabilities
from run_benchmark import score

CALIBRATION_SEEDS = (20261212, 20261213, 20261214, 20261215)
EVALUATION_SEEDS = (20261216, 20261217, 20261218)
CALIBRATION_REPEATS = 100
EVALUATION_REPEATS = 20
ALPHA = 0.05


def upper_quantile(values, tail):
    """Conservative finite-sample order statistic with strict exceedance."""
    if not values or not 0 < tail < 1:
        raise ValueError("invalid calibration sample or tail")
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise ValueError("invalid calibration score")
    rank = math.ceil((len(values) + 1) * (1 - tail))
    if rank > len(values):
        raise ValueError("insufficient calibration observations")
    return sorted(values)[rank - 1]


def fit(size):
    expected, actual = probabilities("stable")
    null = []
    for seed in CALIBRATION_SEEDS:
        rng = random.Random(f"calibration:{seed}:{size}")
        for _ in range(CALIBRATION_REPEATS):
            e = histogram(rng, expected, size)
            a = histogram(rng, actual, size)
            psi, ks, _ = score(e, a)
            null.append((psi, ks))
    # Split the nominal error budget across both OR-rule components.
    return {"psi": upper_quantile([p for p, _ in null], ALPHA / 2),
            "ks": upper_quantile([k for _, k in null], ALPHA / 2),
            "null_pairs": len(null)}


def compare(binary, expected, actual, thresholds):
    psi, ks, predicted = score(expected, actual, thresholds["psi"], thresholds["ks"])
    env = dict(os.environ, DRIFT_PSI_THRESHOLD=str(thresholds["psi"]),
               DRIFT_KS_THRESHOLD=str(thresholds["ks"]))
    process = subprocess.run([str(binary)], input=json.dumps({"expected": expected, "actual": actual}),
                             capture_output=True, text=True, check=True, timeout=5, env=env)
    observed = json.loads(process.stdout)
    parity = all((
        observed["contract_version"] == 2,
        observed["drift_detected"] is predicted,
        math.isclose(observed["psi"], psi, rel_tol=1e-9, abs_tol=1e-9),
        math.isclose(observed["ks_stat"], ks, rel_tol=1e-9, abs_tol=1e-9),
    ))
    return predicted, parity


def evaluate(binary, fitted):
    rows = []
    for seed in EVALUATION_SEEDS:
        for family in FAMILIES:
            expected, actual = probabilities(family)
            for size in SAMPLES:
                rng = random.Random(f"evaluation:{seed}:{family}:{size}")
                for repeat in range(EVALUATION_REPEATS):
                    e, a = histogram(rng, expected, size), histogram(rng, actual, size)
                    fixed, fixed_parity = compare(binary, e, a, {"psi": .2, "ks": .1})
                    calibrated, calibrated_parity = compare(binary, e, a, fitted[size])
                    rows.append({"seed": seed, "family": family, "size": size, "repeat": repeat,
                                 "label": family != "stable", "fixed": fixed, "calibrated": calibrated,
                                 "parity": fixed_parity and calibrated_parity, "expected": e, "actual": a})
    return rows


def paired_metrics(rows):
    return {mode: metrics([{"label": row["label"], "predicted": row[mode]} for row in rows])
            for mode in ("fixed", "calibrated")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    if len(set(SEEDS + CALIBRATION_SEEDS + EVALUATION_SEEDS)) != len(SEEDS + CALIBRATION_SEEDS + EVALUATION_SEEDS):
        raise RuntimeError("calibration/evaluation seed overlap")
    fitted = {size: fit(size) for size in SAMPLES}
    rows = evaluate(binary, fitted)
    groups = []
    for size in SAMPLES:
        for family in FAMILIES:
            selected = [row for row in rows if row["size"] == size and row["family"] == family]
            groups.append({"size": size, "family": family, **paired_metrics(selected)})
    failures = []
    if len(rows) != len(EVALUATION_SEEDS) * len(SAMPLES) * len(FAMILIES) * EVALUATION_REPEATS:
        failures.append("incomplete evaluation")
    if not all(row["parity"] for row in rows):
        failures.append("native/reference disagreement")
    if any(not row["calibrated"] for row in rows if row["family"] == "sparse_support"):
        failures.append("disjoint support positive control missed")
    summary = {
        "schema_version": 1, "scope": "offline synthetic research; not a production policy",
        "commit_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "calibration_seeds": list(CALIBRATION_SEEDS), "evaluation_seeds": list(EVALUATION_SEEDS),
        "nominal_joint_null_tail": ALPHA, "fitted_thresholds": fitted,
        "overall": paired_metrics(rows), "groups": groups, "failures": failures,
        "parity_mismatches": sum(not row["parity"] for row in rows),
    }
    args.output.write_text(json.dumps({"summary": summary, "cases": rows}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if failures:
        raise SystemExit("calibration study contract failed")


if __name__ == "__main__":
    main()
