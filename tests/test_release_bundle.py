"""Release bundle verification with disposable synthetic artifacts."""
import gzip
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.verify_release_bundle import REQUIRED, SERVICES, sha256, verify_bundle, verify_source_archive

TAG = "v0.2.0"
COMMIT = "a" * 40
REPO = "owner/project"
DIGEST = "sha256:" + "b" * 64


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


class ReleaseBundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.evidence = self.root / "image-evidence"
        self.evidence.mkdir()
        archive = self.root / f"sentinelai-{TAG}.tar.gz"
        archive.write_bytes(b"synthetic archive")
        archive.with_name(archive.name + ".sha256").write_text(f"{sha256(archive)}  {archive.name}\n")
        write(self.root / "release-gates.json", {
            "repository": REPO, "source_commit": COMMIT,
            "workflows": {name: {"head_sha": COMMIT, "conclusion": "success", "run_id": 1, "run_attempt": 1}
                          for name in REQUIRED},
        })
        for service in SERVICES:
            scan = self.evidence / f"{service}.vulnerabilities.json"
            sbom = self.evidence / f"{service}.sbom.cdx.json"
            write(scan, {"SchemaVersion": 2, "Results": [{"Target": service, "Vulnerabilities": []}]})
            write(sbom, {"bomFormat": "CycloneDX", "components": [{"name": "synthetic"}]})
            name = "sentinelai-ingestion" if service == "ingestion-service" else f"sentinelai-{service}"
            ref = f"ghcr.io/owner/{name}"
            write(self.evidence / f"{service}.json", {
                "service": service, "source_commit": COMMIT,
                "version_ref": f"{ref}:{TAG[1:]}", "immutable_ref": f"{ref}@{DIGEST}",
                "image_id": DIGEST,
                "sha256": {"vulnerabilities.json": sha256(scan), "sbom.cdx.json": sha256(sbom)},
            })

    def verify(self):
        return verify_bundle(self.root, TAG, COMMIT, REPO)

    def test_valid_bundle(self):
        self.assertTrue(self.verify())

    def test_modified_archive(self):
        (self.root / f"sentinelai-{TAG}.tar.gz").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "source archive checksum"):
            self.verify()

    def test_source_archive_matches_exact_commit(self):
        repo = self.root / "repo"
        repo.mkdir()

        def git(*args):
            return subprocess.check_output(["git", "-C", str(repo), *args])

        git("init", "-q")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "Fixture")
        (repo / "source.txt").write_text("reviewed source")
        git("add", "source.txt")
        git("commit", "-qm", "fixture")
        commit = git("rev-parse", "HEAD").decode().strip()
        data = git("archive", "--format=tar", f"--prefix=sentinelai-{TAG}/", commit)
        archive = self.root / "test.tar.gz"
        archive.write_bytes(gzip.compress(data))
        self.assertTrue(verify_source_archive(archive, TAG, commit, repo))
        for altered in (data[:-1], data + b"x", b"x" + data[1:]):
            archive.write_bytes(gzip.compress(altered))
            with self.assertRaises(ValueError):
                verify_source_archive(archive, TAG, commit, repo)

    def test_missing_manifest(self):
        (self.evidence / "drift-engine.json").unlink()
        with self.assertRaisesRegex(ValueError, "missing image evidence"):
            self.verify()

    def test_wrong_registry(self):
        path = self.evidence / "drift-engine.json"
        data = json.loads(path.read_text())
        data["immutable_ref"] = f"ghcr.io/other/image@{DIGEST}"
        write(path, data)
        with self.assertRaisesRegex(ValueError, "invalid registry digest"):
            self.verify()

    def test_tampered_sbom(self):
        write(self.evidence / "llm-guard.sbom.cdx.json", {})
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.verify()

    def test_high_finding_with_matching_checksum(self):
        path = self.evidence / "llm-guard.vulnerabilities.json"
        write(path, {"SchemaVersion": 2, "Results": [{"Target": "guard", "Vulnerabilities": [{
            "Severity": "HIGH", "VulnerabilityID": "CVE-synthetic",
            "PkgName": "test", "InstalledVersion": "1",
        }]}]})
        manifest = self.evidence / "llm-guard.json"
        data = json.loads(manifest.read_text())
        data["sha256"]["vulnerabilities.json"] = sha256(path)
        write(manifest, data)
        with self.assertRaisesRegex(ValueError, "unresolved vulnerabilities"):
            self.verify()

    def test_incomplete_workflow_inventory(self):
        path = self.root / "release-gates.json"
        data = json.loads(path.read_text())
        data["workflows"].pop(REQUIRED[0])
        write(path, data)
        with self.assertRaisesRegex(ValueError, "workflow evidence incomplete"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
