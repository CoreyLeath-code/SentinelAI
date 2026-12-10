#!/usr/bin/env python3
"""Read-only pre-tag review; never publish or approve a release automatically."""
import argparse
import json
import re
import subprocess
from pathlib import Path

from scripts.check_release_readiness import readiness_blockers
from scripts.check_release_workflows import check_all
from scripts.verify_cloud_evidence import terraform_hashes, verify_delivery


def git(checkout, *args):
    return subprocess.check_output(
        ["git", "-C", str(checkout), *args], text=True, timeout=30,
    ).strip()


def review(checkout, repository, commit, tag, delivery_path, workflow_check=check_all, reference_only=False):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("invalid source commit")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("invalid release tag")
    blockers = []
    if git(checkout, "rev-parse", "HEAD") != commit:
        blockers.append("checkout HEAD differs from approved commit")
    if git(checkout, "status", "--porcelain"):
        blockers.append("checkout is not clean")
    if git(checkout, "tag", "--list", tag):
        blockers.append("release tag already exists locally")
    roadmap = git(checkout, "show", f"{commit}:PRODUCTION_ROADMAP.md")
    blockers.extend(readiness_blockers(roadmap))
    if reference_only and (tag != "v0.2.0" or "Maintainer scope decision for v0.2.0: reference release only" not in roadmap):
        blockers.append("reference-only scope not authorized by committed roadmap for this tag")
    notes = git(checkout, "show", f"{commit}:RELEASE_NOTES_{tag}.md")
    changelog = git(checkout, "show", f"{commit}:CHANGELOG.md")
    if not notes or f"## [{tag[1:]}]" not in changelog:
        blockers.append("release notes or changelog entry missing")
    try:
        workflow_check(repository, commit)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        blockers.append(f"exact-source workflows: {exc}")
    if delivery_path is None:
        if not reference_only:
            blockers.append("approved live Firehose/S3 delivery and cleanup evidence missing")
    else:
        try:
            record = json.loads(delivery_path.read_text(encoding="utf-8"))
            delivery_commit = record.get("source_commit")
            recorded_hashes = terraform_hashes(checkout, delivery_commit)
            verify_delivery(record, delivery_commit, recorded_hashes)
            if recorded_hashes != terraform_hashes(checkout, commit):
                raise ValueError("Terraform configuration changed since the live rehearsal")
            git(checkout, "merge-base", "--is-ancestor", delivery_commit, commit)
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
            blockers.append(f"live delivery evidence rejected: {type(exc).__name__}")
    return {
        "scope": "reference-only" if reference_only else "live-cloud",
        "deferred_acceptance": ["Live AWS/EKS and Snowflake certification"] if reference_only else [],
        "source_commit": commit,
        "tag": tag,
        "automated_blockers": blockers,
        "manual_review_required": [
            "Confirm reference-only scope and disclose unverified cloud deployments" if reference_only
            else "Confirm trusted live delivery evidence and operator approval",
            "Confirm optional cloud paths remain disabled until separately approved" if reference_only
            else "Confirm EKS identity, private connectivity and workload delivery",
            "Review exact-source enforcing image scans and rollback evidence",
            "Confirm remote tag absence and maintainer release authorization",
        ],
        "release_authorized": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path("."))
    parser.add_argument("--repository", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--delivery-evidence", type=Path)
    parser.add_argument("--reference-only", action="store_true", help="Use explicitly scoped v0.2.0 reference release")
    args = parser.parse_args()
    try:
        report = review(args.checkout, args.repository, args.commit, args.tag, args.delivery_evidence,
                        reference_only=args.reference_only)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Pre-tag review failed: {exc}\n")
    print(json.dumps(report, indent=2))
    if report["automated_blockers"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
