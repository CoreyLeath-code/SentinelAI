#!/usr/bin/env python3
"""Verify the complete release evidence bundle before publishing or deploying."""
import argparse
import gzip
import hashlib
import json
import re
import subprocess
from pathlib import Path

from scripts.check_image_vulnerabilities import findings
from scripts.check_release_workflows import REQUIRED

SERVICES = ("ingestion-service", "drift-engine", "llm-guard", "streamlit-dashboard")
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(data, dict), f"invalid object: {path.name}")
    return data


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_source_archive(archive, tag, commit, checkout):
    """Compare the exact decompressed archive to Git's reviewed commit archive."""
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag), "invalid tag")
    require(SHA.fullmatch(commit), "invalid commit")
    # The repository is small; bound the Git process and compare streaming hashes.
    expected = subprocess.check_output(
        ["git", "-C", str(checkout), "archive", "--format=tar",
         f"--prefix=sentinelai-{tag}/", commit], timeout=120,
    )
    expected_digest = hashlib.sha256(expected).hexdigest()
    actual = hashlib.sha256()
    remaining = len(expected)
    with gzip.open(archive, "rb") as stream:
        while remaining:
            chunk = stream.read(min(1024 * 1024, remaining))
            require(bool(chunk), "truncated source archive")
            actual.update(chunk)
            remaining -= len(chunk)
        require(not stream.read(1), "unexpected trailing source archive bytes")
    require(actual.hexdigest() == expected_digest, "source archive differs from approved Git commit")
    return True


def verify_bundle(root, tag, commit, repository, source_checkout=None):
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag), "invalid tag")
    require(SHA.fullmatch(commit), "invalid commit")
    require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository), "invalid repository")
    archive = root / f"sentinelai-{tag}.tar.gz"
    checksum = archive.with_name(archive.name + ".sha256")
    require(checksum.read_text().strip() == f"{sha256(archive)}  {archive.name}", "source archive checksum mismatch")
    if source_checkout is not None:
        verify_source_archive(archive, tag, commit, source_checkout)
    gates = read_json(root / "release-gates.json")
    require(gates.get("repository") == repository and gates.get("source_commit") == commit, "workflow source mismatch")
    workflows = gates.get("workflows", {})
    require(isinstance(workflows, dict) and set(workflows) == set(REQUIRED), "workflow evidence incomplete")
    for name, run in workflows.items():
        require(isinstance(run, dict), f"invalid run: {name}")
        require(run.get("head_sha") == commit and run.get("conclusion") == "success", f"failed run: {name}")
        for key in ("run_id", "run_attempt"):
            value = run.get(key)
            require(isinstance(value, int) and not isinstance(value, bool) and value > 0, f"invalid {key}: {name}")
    evidence = root / "image-evidence"
    expected = {service + suffix for service in SERVICES for suffix in (".json", ".sbom.cdx.json", ".vulnerabilities.json")}
    require({path.name for path in evidence.iterdir()} == expected, "unexpected or missing image evidence")
    for service in SERVICES:
        manifest = read_json(evidence / f"{service}.json")
        require(manifest.get("service") == service and manifest.get("source_commit") == commit, f"source mismatch: {service}")
        package = "sentinelai-ingestion" if service == "ingestion-service" else f"sentinelai-{service}"
        repo = f"ghcr.io/{repository.split('/')[0].lower()}/{package}"
        require(manifest.get("version_ref") == f"{repo}:{tag[1:]}", f"version mismatch: {service}")
        immutable = manifest.get("immutable_ref", "")
        require(isinstance(immutable, str) and immutable.startswith(repo + "@") and DIGEST.fullmatch(immutable.split("@", 1)[1]), f"invalid registry digest: {service}")
        require(DIGEST.fullmatch(manifest.get("image_id", "")), f"invalid image ID: {service}")
        checksums = manifest.get("sha256", {})
        require(isinstance(checksums, dict), f"invalid checksums: {service}")
        for filename in ("vulnerabilities.json", "sbom.cdx.json"):
            file = evidence / f"{service}.{filename}"
            require(checksums.get(filename) == sha256(file), f"checksum mismatch: {file.name}")
        require(not findings(read_json(evidence / f"{service}.vulnerabilities.json")), f"unresolved vulnerabilities: {service}")
        sbom = read_json(evidence / f"{service}.sbom.cdx.json")
        require(sbom.get("bomFormat") == "CycloneDX" and isinstance(sbom.get("components"), list) and sbom["components"], f"invalid SBOM: {service}")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--source-checkout", type=Path, default=Path("."),
                        help="reviewed Git checkout containing the approved source commit")
    args = parser.parse_args()
    try:
        verify_bundle(args.root, args.tag, args.commit, args.repository, args.source_checkout)
    except (OSError, EOFError, ValueError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Invalid release bundle: {exc}\n")
    print("Verified source archive, all workflow records, four image manifests, SBOMs and enforcing scan evidence")


if __name__ == "__main__":
    main()
