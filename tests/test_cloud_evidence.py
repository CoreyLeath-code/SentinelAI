import copy
import tempfile
import subprocess
import unittest
from datetime import datetime, timezone
from pathlib import Path

from scripts.verify_cloud_evidence import terraform_hashes, verify_delivery

SHA = "a" * 40
HASHES = {"main.tf": "b" * 64}


def fixture():
    return {
        "schema_version": 1,
        "scope": "disposable-firehose-s3",
        "source_commit": SHA,
        "region": "us-east-1",
        "project": "sentinel-smoke-0123456789ab",
        "completed_at": "2026-01-01T00:00:00+00:00",
        "delivery": {"encrypted": True, "synthetic_records": 1, "objects": 1},
        "cleanup": {"terraform_state_empty": True, "remote_absence_verified": True},
        "terraform_sha256": HASHES,
        "eks_identity_verified": False,
    }


class CloudEvidenceTests(unittest.TestCase):
    def test_valid_record(self):
        self.assertTrue(verify_delivery(fixture(), SHA, HASHES))

    def test_invalid_records(self):
        for field, value in (
            ("source_commit", "c" * 40),
            ("terraform_sha256", {}),
            ("eks_identity_verified", True),
            ("completed_at", "2099-01-01T00:00:00+00:00"),
            ("completed_at", "2026-01-01T00:00:00"),
            ("cleanup", {"terraform_state_empty": True, "remote_absence_verified": False}),
            ("delivery", {"encrypted": True, "synthetic_records": True, "objects": 1}),
            ("project", "production"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                record = copy.deepcopy(fixture())
                record[field] = value
                verify_delivery(record, SHA, HASHES, datetime(2026, 12, 9, tzinfo=timezone.utc))

    def test_committed_hashes_not_worktree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", "-C", directory, *args], text=True).strip()
            git("init", "-q")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "user.name", "Fixture")
            (root / "terraform").mkdir()
            source = root / "terraform/main.tf"
            source.write_text("fixture")
            lock = root / "terraform/.terraform.lock.hcl"
            lock.write_text("reviewed provider lock")
            git("add", "terraform")
            git("commit", "-qm", "fixture")
            commit = git("rev-parse", "HEAD")
            before = terraform_hashes(root, commit)
            source.write_text("modified")
            lock.write_text("modified provider lock")
            self.assertEqual(terraform_hashes(root, commit), before)
            self.assertEqual(set(before), {"main.tf", ".terraform.lock.hcl"})


if __name__ == "__main__":
    unittest.main()
