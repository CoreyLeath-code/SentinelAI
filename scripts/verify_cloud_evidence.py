#!/usr/bin/env python3
"""Validate disposable delivery evidence against reviewed Terraform source.

This verifies consistency, not the authenticity of the operator's live AWS claims.
"""
import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def terraform_hashes(checkout, commit):
    require(re.fullmatch(r"[a-f0-9]{40}", commit), "invalid source commit")
    files = subprocess.check_output(
        ["git", "-C", str(checkout), "ls-tree", "--name-only", commit, "terraform/"],
        text=True, timeout=15,
    ).splitlines()
    paths = sorted(name for name in files if re.fullmatch(r"terraform/[A-Za-z0-9_.-]+\.tf", name))
    require(bool(paths), "no tracked Terraform source at approved commit")
    if "terraform/.terraform.lock.hcl" in files:
        paths.append("terraform/.terraform.lock.hcl")
    return {
        Path(name).name: hashlib.sha256(subprocess.check_output(
            ["git", "-C", str(checkout), "show", f"{commit}:{name}"], timeout=15,
        )).hexdigest()
        for name in paths
    }


def verify_delivery(record, commit, hashes, now=None):
    require(isinstance(record, dict), "invalid evidence object")
    require(type(record.get("schema_version")) is int and record["schema_version"] == 1,
            "unsupported schema")
    require(record.get("source_commit") == commit and re.fullmatch(r"[a-f0-9]{40}", commit),
            "source mismatch")
    require(record.get("scope") == "disposable-firehose-s3" and record.get("region") == "us-east-1",
            "scope mismatch")
    require(isinstance(record.get("project"), str), "missing disposable project")
    require(re.fullmatch(r"sentinel-smoke-[0-9a-f]{12}", record["project"]), "invalid disposable project")
    completed = datetime.fromisoformat(record.get("completed_at", ""))
    require(completed.tzinfo is not None and completed <= (now or datetime.now(timezone.utc)),
            "invalid completion timestamp")
    delivery = record.get("delivery")
    require(isinstance(delivery, dict) and delivery.get("encrypted") is True, "missing encrypted delivery")
    for key in ("synthetic_records", "objects"):
        require(type(delivery.get(key)) is int and delivery[key] > 0, "invalid delivery count")
    require(delivery["objects"] <= 10, "invalid object count")
    cleanup = record.get("cleanup")
    require(isinstance(cleanup, dict), "incomplete cleanup")
    require(cleanup.get("terraform_state_empty") is True, "incomplete cleanup")
    require(cleanup.get("remote_absence_verified") is True, "incomplete cleanup")
    require(record.get("eks_identity_verified") is False, "direct PUT evidence cannot certify EKS identity")
    require(isinstance(hashes, dict) and bool(hashes) and record.get("terraform_sha256") == hashes,
            "Terraform source hashes mismatch")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--checkout", type=Path, default=Path("."))
    args = parser.parse_args()
    try:
        record = json.loads(args.evidence.read_text(encoding="utf-8"))
        verify_delivery(record, args.commit, terraform_hashes(args.checkout, args.commit))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Cloud evidence rejected: {exc}\n")
    print("Delivery evidence consistent with approved source; independent operator review and EKS acceptance still required")


if __name__ == "__main__":
    main()
