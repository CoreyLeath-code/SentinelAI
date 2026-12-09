"""Summarize Go coverprofile statement counts without including dependencies."""
import argparse
import json
from pathlib import Path
import re
import subprocess

BLOCK = re.compile(r"^(\S+\.go):\d+\.\d+,\d+\.\d+ (\d+) (\d+)$")


def summarize(profile):
    lines = profile.splitlines()
    if not lines or lines[0] not in ("mode: atomic", "mode: count", "mode: set"):
        raise ValueError("invalid Go coverage mode")
    files = {}
    seen = set()
    for line in lines[1:]:
        match = BLOCK.fullmatch(line)
        if not match:
            raise ValueError("invalid coverage block")
        path, statements, count = match.groups()
        if not path.startswith("sentinel/ingestion-service/") or path.endswith("_test.go"):
            raise ValueError("unexpected coverage source")
        identity = line.rsplit(" ", 2)[0]
        if identity in seen:
            raise ValueError("duplicate coverage block")
        seen.add(identity)
        entry = files.setdefault(path, {"statements": 0, "covered_statements": 0})
        entry["statements"] += int(statements)
        if int(count):
            entry["covered_statements"] += int(statements)
    if not files or any(not entry["statements"] for entry in files.values()):
        raise ValueError("missing executable statements")
    for entry in files.values():
        entry["statement_coverage_percent"] = 100 * entry["covered_statements"] / entry["statements"]
    total = sum(entry["statements"] for entry in files.values())
    covered = sum(entry["covered_statements"] for entry in files.values())
    auth = files.get("sentinel/ingestion-service/auth.go")
    if auth is None:
        raise ValueError("authentication module missing")
    return {"files": files, "statements": total, "covered_statements": covered,
            "statement_coverage_percent": 100 * covered / total,
            "authentication_gate_passed": auth["statement_coverage_percent"] >= 80}


# Floors are rounded down from the verified PR #150 combined baseline.
INTEGRATION_FLOORS = {
    "auth.go": 100, "firehose.go": 76, "main.go": 54,
    "outbox.go": 84, "outbox_batch.go": 88, "outbox_deadletter.go": 49,
    "outbox_metrics.go": 80, "outbox_worker.go": 55, "request_logging.go": 66,
}


def integration_gate(result):
    errors = []
    if result["statement_coverage_percent"] < 64.6:
        errors.append("aggregate statement coverage below 64.6 percent")
    for name, minimum in INTEGRATION_FLOORS.items():
        row = result["files"].get("sentinel/ingestion-service/" + name)
        if row is None or row["statement_coverage_percent"] < minimum:
            errors.append(name + ": missing or below verified floor")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--integration-gate", action="store_true")
    args = parser.parse_args()
    result = summarize(args.profile.read_text(encoding="utf-8"))
    if args.integration_gate:
        result["integration_gate_failures"] = integration_gate(result)
    result["commit_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if not result["authentication_gate_passed"]:
        raise SystemExit("authentication statement coverage below 80 percent")
    if result.get("integration_gate_failures"):
        raise SystemExit("integration statement coverage regressed")


if __name__ == "__main__":
    main()
