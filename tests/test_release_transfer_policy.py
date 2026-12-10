"""Check that an exact-image transfer cannot bypass vulnerability enforcement."""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTransferPolicyTests(unittest.TestCase):
    def test_transfer_rejects_high_and_critical_before_docker_load(self):
        for severity in ("HIGH", "CRITICAL", None):
            with self.subTest(severity=severity), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
                image_id = "sha256:" + "a" * 64
                (root / "image.tar.gz").write_bytes(b"synthetic")
                (root / "image-id.txt").write_text(image_id + "\n")
                (root / "source-commit.txt").write_text(commit + "\n")
                (root / "sbom.cdx.json").write_text("{}")
                issues = [] if severity is None else [{
                    "Severity": severity, "VulnerabilityID": "CVE-SYNTHETIC",
                    "PkgName": "fixture", "InstalledVersion": "1",
                }]
                report = {"SchemaVersion": 2, "Results": [{"Target": "fixture", "Vulnerabilities": issues}]}
                (root / "vulnerabilities.json").write_text(json.dumps(report))
                names = ("image.tar.gz", "image-id.txt", "source-commit.txt", "vulnerabilities.json", "sbom.cdx.json")
                sums = "".join(f"{hashlib.sha256((root / name).read_bytes()).hexdigest()}  {name}\n" for name in names)
                (root / "SHA256SUMS").write_text(sums)
                docker = root / "docker"
                docker.write_text(
                    '#!/bin/sh\n'
                    'if [ "$1" = load ]; then touch "$DOCKER_LOAD_MARKER"; exit 0; fi\n'
                    'if [ "$1" = image ] && [ "$2" = inspect ]; then\n'
                    '  case "$5" in\n'
                    '    "{{.Id}}") printf "%s\\n" "$FIXTURE_IMAGE_ID" ;;\n'
                    '    *) printf "%s\\n" "$FIXTURE_COMMIT" ;;\n'
                    '  esac\n'
                    '  exit 0\n'
                    'fi\n'
                    'exit 2\n'
                )
                docker.chmod(0o700)
                marker = root / "loaded"
                env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"],
                           RELEASE_ENFORCE="false", DOCKER_LOAD_MARKER=str(marker),
                           FIXTURE_IMAGE_ID=image_id, FIXTURE_COMMIT=commit)
                result = subprocess.run(
                    ["bash", "scripts/verify_release_candidate.sh", "ingestion-service", str(root)],
                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
                )
                if severity is None:
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertTrue(marker.exists())
                else:
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertFalse(marker.exists())
                    self.assertIn('"enforced": true', result.stdout)


if __name__ == "__main__":
    unittest.main()
