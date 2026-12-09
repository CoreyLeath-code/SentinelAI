"""Offline tests for the explicitly opt-in Firehose drill."""
import gzip
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import firehose_live_smoke as smoke


class SmokeContract(unittest.TestCase):
    def test_explicit_approval(self):
        with patch("sys.argv", ["smoke", "--account", "123456789012"]):
            with self.assertRaises(SystemExit):
                smoke.parse_args()

    def test_account_mismatch(self):
        with patch.object(smoke, "aws_json", return_value={"Account": "000000000000"}):
            with self.assertRaises(RuntimeError):
                smoke.require_account("123456789012", {}, Path("."))

    def test_create_only_plan(self):
        def plan(actions, mode="managed"):
            return {"resource_changes": [{"mode": mode, "change": {"actions": actions}}]}
        smoke.validate_plan(plan(["create"]))
        smoke.validate_plan(plan(["read"], "data"))
        for actions in (["delete"], ["update"], ["delete", "create"], ["no-op"]):
            with self.subTest(actions=actions), self.assertRaises(RuntimeError):
                smoke.validate_plan(plan(actions))

    def test_exact_marker_and_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "delivery.gz"
            path.write_bytes(gzip.compress(b'other\n{"synthetic":true}\n'))
            self.assertTrue(smoke.contains_marker(path, b'{"synthetic":true}'))
            self.assertFalse(smoke.contains_marker(path, b'synthetic'))
            path.write_bytes(gzip.compress(b"x" * 1_048_577))
            with self.assertRaises(RuntimeError):
                smoke.contains_marker(path, b"x")

    def test_cleanup_fails_closed(self):
        for rc, stderr, expected in [(0, "", False), (254, "(403)", False),
                                     (254, "(404)", True)]:
            with self.subTest(rc=rc, stderr=stderr):
                result = subprocess.CompletedProcess([], rc, "", stderr)
                with patch.object(smoke.subprocess, "run", return_value=result):
                    if expected:
                        smoke.require_absent(["s3api"], "(404)", {}, Path("."))
                    else:
                        with self.assertRaises(RuntimeError):
                            smoke.require_absent(["s3api"], "(404)", {}, Path("."))


if __name__ == "__main__":
    unittest.main()
