#!/usr/bin/env python3
"""Require successful main-push workflows for the exact tagged source commit."""
import argparse
import json
import re
import subprocess
from pathlib import Path

REQUIRED = (
    "ci.yml", "ci-cd.yml", "benchmarks.yml", "security.yml", "sast.yml",
    "codeql.yml", "data-validation.yml", "container-security.yml",
    "aws-telemetry.yml", "python-service-security.yml", "frontend-security.yml",
)


def select_success(report, sha, repository):
    if not isinstance(report, dict):
        raise ValueError("invalid workflow inventory")
    runs = report.get("workflow_runs")
    count = report.get("total_count")
    if not isinstance(runs, list) or not isinstance(count, int) or isinstance(count, bool) or count != len(runs) or not runs:
        raise ValueError("missing or truncated workflow inventory")
    for run in runs:
        if not isinstance(run, dict):
            raise ValueError("invalid workflow run")
        identity = (run.get("head_sha"), run.get("head_branch"), run.get("event"))
        if identity != (sha, "main", "push"):
            raise ValueError("workflow source identity mismatch")
        if (run.get("head_repository") or {}).get("full_name") != repository:
            raise ValueError("workflow source identity mismatch")
        if any(not isinstance(run.get(key), int) or isinstance(run[key], bool) or run[key] < 1
               for key in ("id", "run_number", "run_attempt")):
            raise ValueError("invalid workflow run identity")
    latest = max(runs, key=lambda run: (run["run_number"], run["run_attempt"], run["id"]))
    if latest.get("status") != "completed" or latest.get("conclusion") != "success":
        raise ValueError("latest exact-source workflow has not succeeded")
    return {"run_id": latest["id"], "run_attempt": latest["run_attempt"],
            "head_sha": sha, "conclusion": "success"}


def fetch_runs(repository, workflow, sha):
    # gh authenticates via the runner's read-only GH_TOKEN. No token is printed.
    result = subprocess.run(
        ["gh", "api", "--method", "GET",
         f"repos/{repository}/actions/workflows/{workflow}/runs",
         "-f", f"head_sha={sha}", "-f", "event=push", "-f", "branch=main",
         "-F", "per_page=100"],
        check=True, capture_output=True, text=True, timeout=45,
    )
    return json.loads(result.stdout)


def check_all(repository, sha, fetch=fetch_runs):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("invalid repository")
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("invalid source SHA")
    evidence = {}
    blockers = []
    for workflow in REQUIRED:
        try:
            evidence[workflow] = select_success(fetch(repository, workflow, sha), sha, repository)
        except (ValueError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
            blockers.append(f"release blocked by {workflow}: {type(exc).__name__}")
    if blockers:
        raise ValueError("\n".join(blockers))
    return {"repository": repository, "source_commit": sha, "workflows": evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        evidence = check_all(args.repository, args.sha)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")
    print(f"Verified {len(REQUIRED)} exact-source main-push workflows")


if __name__ == "__main__":
    main()
