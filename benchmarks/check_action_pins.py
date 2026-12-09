"""Enforce immutable remote action and reusable workflow references."""
import re
from pathlib import Path

import yaml

COMMIT = re.compile(r"[0-9a-fA-F]{40}")
DIGEST = re.compile(r"sha256:[0-9a-fA-F]{64}")


def immutable(reference):
    if not isinstance(reference, str):
        return False
    if reference.startswith("./"):
        return "@" not in reference
    name, sep, revision = reference.rpartition("@")
    if not sep or not name:
        return False
    if name.startswith("docker://"):
        return DIGEST.fullmatch(revision) is not None
    return "/" in name and COMMIT.fullmatch(revision) is not None


def check_workflow(source):
    workflow = yaml.safe_load(source)
    failures = []
    if not isinstance(workflow, dict) or not isinstance(workflow.get("jobs"), dict):
        return ["missing jobs mapping"]
    for job_name, job in workflow["jobs"].items():
        if not isinstance(job, dict):
            failures.append(f"{job_name}: invalid job")
            continue
        if "uses" in job and not immutable(job["uses"]):
            failures.append(f"{job_name}: mutable reusable workflow: {job['uses']}")
        for index, step in enumerate(job.get("steps", []), 1):
            if "uses" in step and not immutable(step["uses"]):
                failures.append(f"{job_name} step {index}: mutable action: {step['uses']}")
    return failures


def main():
    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    paths = sorted(set(root.glob("*.yml")) | set(root.glob("*.yaml")))
    if not paths:
        raise SystemExit("no workflow files found")
    failures = []
    for path in paths:
        try:
            failures.extend(f"{path.name}: {issue}" for issue in check_workflow(path.read_text()))
        except (OSError, yaml.YAMLError, TypeError, AttributeError) as exc:
            failures.append(f"{path.name}: invalid workflow ({type(exc).__name__})")
    for failure in failures:
        print(failure)
    if failures:
        raise SystemExit(1)
    print(f"Immutable action references verified across {len(paths)} workflow files")


if __name__ == "__main__":
    main()
