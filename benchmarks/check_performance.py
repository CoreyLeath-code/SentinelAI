"""Validate benchmark evidence against versioned provisional regression budgets."""
import argparse
import json
import math
from pathlib import Path

BASELINE = Path(__file__).with_name("performance_baseline_v1.json")


def check(kind, result, baseline):
    errors = []

    def require(condition, message):
        if not condition:
            errors.append(message)

    def limit(value, threshold, minimum, label):
        valid = isinstance(value, (float, int)) and not isinstance(value, bool)
        if not valid or not math.isfinite(value) or value < 0:
            errors.append(label + ": invalid measurement")
            return
        if minimum and value < threshold:
            errors.append(label + ": below minimum")
        if not minimum and value > threshold:
            errors.append(label + ": above maximum")

    require(result["schema_version"] == 1, "unsupported evidence schema")
    require(bool(result["commit_sha"]), "missing tested commit")
    profile = baseline["profile"]
    env = result["environment"]
    platform = env["platform"]
    cpu_count = env.get("logical_cpus", env.get("cpu_count"))
    comparable = all((
        platform.startswith(profile["platform_prefix"]),
        profile["architecture"] in platform,
        cpu_count == profile["logical_cpus"],
        env["python"].startswith(profile["python_prefix"]),
    ))
    if not comparable:
        errors.append("runner profile differs; review and version a new baseline")
        return errors

    if kind == "native":
        require(result["contract_version"] == 2, "native contract version")
        require(result["seed"] == 20261208, "native seed changed")
        scenarios = result["scenarios"]
        observed = {(row["bins"], row["concurrency"]): row for row in scenarios}
        expected = {(row["bins"], row["concurrency"]) for row in baseline["native"]}
        require(set(observed) == expected and len(scenarios) == len(expected),
                "native scenario coverage")
        budgets = baseline["native_limits"]
        for ref in baseline["native"]:
            key = (ref["bins"], ref["concurrency"])
            if key not in observed:
                continue
            row = observed[key]
            require(row["attempts"] == row["successes"] == 200 and row["errors"] == 0,
                    f"native {key}: workload or errors")
            limit(row["throughput_successes_s"],
                  ref["ops"] * budgets["minimum_throughput_fraction"], True, f"native {key} throughput")
            limit(row["latency_ms"]["p95"],
                  ref["p95"] * budgets["maximum_p95_multiplier"], False, f"native {key} p95")
    elif kind == "http":
        budgets = baseline["http_limits"]
        scenarios = result["scenarios"]
        observed = {row["phase"]: row for row in scenarios}
        require(set(observed) == {"baseline", "stress", "recovery"} and len(scenarios) == 3,
                "HTTP scenario coverage")
        for name, count in (("baseline", 200), ("stress", 1200), ("recovery", 80)):
            if name not in observed:
                continue
            row = observed[name]
            require(row["attempts"] == count, name + " workload changed")
            codes = row["status_counts"]
            require(sum(codes.values()) == count, name + " response accounting")
            allowed = {"202", "429"} if name == "stress" else {"202"}
            require(set(codes) <= allowed and codes.get("202", 0) > 0, name + " unexpected response")
            if name != "stress":
                limit(row["accepted_per_second"], budgets["minimum_paced_accepted_rps"], True, name + " throughput")
            maximum = budgets["maximum_stress_p95_ms"] if name == "stress" else budgets["maximum_paced_p95_ms"]
            limit(row["accepted_latency_ms"]["p95"], maximum, False, name + " p95")
        require(result["auth_denial_status"] == 401 and result["retry_status"] == 202,
                "HTTP authentication or replay contract")
        require(result["accepted_unique"] == sum(row["status_counts"].get("202", 0) for row in scenarios),
                "HTTP accepted event accounting")
        require(result["accepted_unique"] == result["persisted_rows"] > 0, "HTTP persistence count")
    elif kind == "soak":
        mode = result["mode"]
        require(mode in ("short", "full"), "unknown soak mode")
        full = mode == "full"
        budgets = baseline["full_soak_limits" if full else "short_soak_limits"]
        duration, rate = (1800, 100) if full else (15, 40)
        require(result["duration_target_seconds"] == duration and result["scheduled_rate_rps"] == rate,
                "soak workload changed")
        require(result["scheduled"] == duration * rate, "soak arrival count")
        require(result["scheduled"] == sum(result["status_counts"].values()) + result["missed_arrivals"],
                "soak arrival accounting")
        require(result["accepted_unique"] == result["status_counts"].get("202", 0),
                "soak acknowledged event accounting")
        require(result["elapsed_seconds_including_drain"] >= duration, "soak duration")
        require(result["accepted_unique"] == result["persisted_rows"] > 0, "soak persistence count")
        require(result["container_restarts_unchanged"] is True, "container restarted")
        require(not result["monitor_errors"] and len(result["resources"]) == 5,
                "missing resource coverage")
        require(result["resource_sample_count"] >= 2, "insufficient resource samples")
        limit(result["max_sample_gap_seconds"], budgets["maximum_sample_gap_seconds"], False, "resource sample gap")
        limit(result["accepted_per_second"], budgets["minimum_accepted_rps"], True, "soak throughput")
        limit(result["accepted_latency_ms"]["p95"], budgets["maximum_p95_ms"], False, "soak p95")
        fraction = (result["scheduled"] - result["accepted_unique"]) / result["scheduled"]
        require(math.isclose(fraction, result["failure_fraction"]), "soak failure accounting")
        if full:
            require(0 <= fraction < budgets["maximum_failure_fraction_exclusive"], "full soak failure rate")
        else:
            limit(fraction, budgets["maximum_failure_fraction"], False, "short soak failure rate")
    else:
        raise ValueError("unknown benchmark kind")

    if kind != "native":
        require(not result["failures"], "benchmark reported failure")
        for field in ("missing_accepted", "unexpected_rows", "duplicate_rows"):
            require(result[field] == 0, field)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("native", "http", "soak"))
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    baseline = json.loads(BASELINE.read_text())
    result = json.loads(args.evidence.read_text())
    errors = check(args.kind, result, baseline)
    print(json.dumps({"baseline_version": baseline["version"], "kind": args.kind,
                      "tested_commit": result["commit_sha"], "passed": not errors,
                      "failures": errors}, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
