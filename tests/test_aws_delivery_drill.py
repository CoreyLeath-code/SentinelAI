"""Offline contracts for the opt-in AWS delivery rehearsal."""
import gzip
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import drill_aws_delivery as drill

ACCOUNT = "123456789012"
PROJECT = "sentinel-smoke-0123456789ab"
STREAM = PROJECT + "-telemetry"
BUCKET = f"{PROJECT}-telemetry-{ACCOUNT}-{drill.REGION}"


def description():
    return {
        "DeliveryStreamARN": f"arn:aws:firehose:{drill.REGION}:{ACCOUNT}:deliverystream/{STREAM}",
        "DeliveryStreamStatus": "ACTIVE",
        "DeliveryStreamType": "DirectPut",
        "DeliveryStreamEncryptionConfiguration": {"Status": "ENABLED"},
        "Destinations": [{"ExtendedS3DestinationDescription": {
            "BucketARN": "arn:aws:s3:::" + BUCKET,
            "Prefix": "inference/year=example/",
            "CompressionFormat": "GZIP",
        }}],
    }


def plan_json():
    changes = []
    for address in sorted(drill.EXPECTED_RESOURCES):
        after = {}
        if address == "aws_s3_bucket.sentinel_logs":
            after = {"bucket": BUCKET, "force_destroy": True}
        if address == "aws_kinesis_firehose_delivery_stream.sentinel_telemetry":
            after = {"name": STREAM}
        names = {
            "aws_ecr_repository.sentinel_repo": PROJECT + "-repo",
            "aws_iam_role.firehose": PROJECT + "-firehose-delivery",
            "aws_iam_role_policy.firehose_delivery": PROJECT + "-firehose-delivery",
            "aws_iam_policy.firehose_writer": PROJECT + "-firehose-writer",
            "aws_cloudwatch_log_group.firehose": "/aws/firehose/" + STREAM,
            "aws_cloudwatch_log_stream.firehose": "S3Delivery",
        }
        if address in names:
            after = {"name": names[address]}
        changes.append({"address": address, "mode": "managed",
                        "change": {"actions": ["create"], "after": after}})
    return json.dumps({"resource_changes": changes})


class DeliveryDrillTests(unittest.TestCase):
    def test_reject_unexpected_plan(self):
        plan = json.loads(plan_json())
        drill.verify_plan(plan, ACCOUNT, PROJECT)
        plan["resource_changes"][0]["change"]["actions"] = ["delete", "create"]
        with self.assertRaisesRegex(RuntimeError, "only new resources"):
            drill.verify_plan(plan, ACCOUNT, PROJECT)

    def test_reject_foreign_resource_names(self):
        for address in ("aws_ecr_repository.sentinel_repo", "aws_iam_role.firehose",
                        "aws_iam_role_policy.firehose_delivery", "aws_iam_policy.firehose_writer",
                        "aws_cloudwatch_log_group.firehose", "aws_cloudwatch_log_stream.firehose"):
            plan = json.loads(plan_json())
            change = next(item for item in plan["resource_changes"] if item["address"] == address)
            change["change"]["after"]["name"] = "foreign-resource"
            with self.subTest(address=address), self.assertRaisesRegex(RuntimeError, "unexpected planned resource name"):
                drill.verify_plan(plan, ACCOUNT, PROJECT)

    def test_stream_identity_and_encryption(self):
        drill.verify_stream(description(), STREAM, BUCKET, ACCOUNT)
        for field, bad in [
            ("DeliveryStreamStatus", "DELETING"),
            ("DeliveryStreamARN", "unexpected"),
            ("DeliveryStreamEncryptionConfiguration", {"Status": "DISABLED"}),
        ]:
            changed = description()
            changed[field] = bad
            with self.assertRaises(RuntimeError):
                drill.verify_stream(changed, STREAM, BUCKET, ACCOUNT)

    def test_payload_exact_match_and_bound(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.gz"
            expected = {"event_id": PROJECT}
            for body in [b'{"event_id":"foreign"}\n', b"x" * 65537]:
                with gzip.open(path, "wb") as handle:
                    handle.write(body)
                with self.assertRaises(RuntimeError):
                    drill.verify_payload(path, expected)
            with gzip.open(path, "wb") as handle:
                handle.write((json.dumps(expected) + "\n").encode())
            self.assertEqual(drill.verify_payload(path, expected), 1)

    def test_cleanup_on_success_and_failure(self):
        for failure in [None, RuntimeError("delivery failed")]:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                run = Mock(side_effect=["", "", plan_json(), "", "", ""])
                smoke = Mock(side_effect=failure)
                if failure:
                    with self.assertRaisesRegex(RuntimeError, "delivery failed"):
                        drill.lifecycle(Path(directory), ACCOUNT, PROJECT, run, smoke, Mock(), Mock())
                else:
                    drill.lifecycle(Path(directory), ACCOUNT, PROJECT, run, smoke, Mock(), Mock())
                operations = [call.args[0][1] for call in run.call_args_list]
                self.assertEqual(operations, ["init", "plan", "show", "apply", "destroy", "state"])
                self.assertIn("-lockfile=readonly", run.call_args_list[0].args[0])
                self.assertIn("telemetry_bucket_force_destroy=true", run.call_args_list[4].args[0])
                self.assertIn(f"project_name={PROJECT}", run.call_args_list[4].args[0])

    def test_partial_apply_failure_still_cleans(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Mock(side_effect=["", "", plan_json(), RuntimeError("apply failed"), "", ""])
            smoke = Mock()
            with self.assertRaisesRegex(RuntimeError, "apply failed"):
                drill.lifecycle(Path(directory), ACCOUNT, PROJECT, run, smoke, Mock(), Mock())
            smoke.assert_not_called()
            self.assertEqual(run.call_args_list[4].args[0][1], "destroy")

    def test_cleanup_failure_is_not_success(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Mock(side_effect=["", "", plan_json(), "", "", "aws_s3_bucket.sentinel_logs"])
            with self.assertRaisesRegex(RuntimeError, "resources remain"):
                drill.lifecycle(Path(directory), ACCOUNT, PROJECT, run, Mock(), Mock(), Mock())

    def test_remote_cleanup_fails_closed(self):
        missing_stream = subprocess.CalledProcessError(254, [], stderr="(ResourceNotFoundException)")
        missing_bucket = subprocess.CalledProcessError(254, [], stderr="(404)")
        missing_repo = subprocess.CalledProcessError(254, [], stderr="(RepositoryNotFoundException)")
        missing_iam = subprocess.CalledProcessError(254, [], stderr="(NoSuchEntity)")
        absent = [missing_stream, missing_bucket, missing_repo, missing_iam, missing_iam]
        with patch.object(drill, "aws", side_effect=absent + [{"logGroups": []}]):
            drill.verify_remote_cleanup(Path("."), ACCOUNT, PROJECT)
        for log_response in ({"logGroups": [{"logGroupName": "/aws/firehose/" + STREAM}]},
                             {"logGroups": [], "NextToken": "next"}, {}):
            with patch.object(drill, "aws", side_effect=absent + [log_response]):
                with self.assertRaises(RuntimeError):
                    drill.verify_remote_cleanup(Path("."), ACCOUNT, PROJECT)
        for index in range(len(absent)):
            denied = list(absent)
            denied[index] = subprocess.CalledProcessError(254, [], stderr="(AccessDeniedException)")
            with patch.object(drill, "aws", side_effect=denied):
                with self.assertRaises(RuntimeError):
                    drill.verify_remote_cleanup(Path("."), ACCOUNT, PROJECT)
        for result in ({}, subprocess.CalledProcessError(254, [], stderr="(403)")):
            with patch.object(drill, "aws", side_effect=[result]):
                with self.assertRaises(RuntimeError):
                    drill.verify_remote_cleanup(Path("."), ACCOUNT, PROJECT)

    def test_changed_identity_blocks_destroy(self):
        run = Mock(side_effect=["", "", plan_json(), ""])
        identity = Mock(side_effect=[None, RuntimeError("AWS account mismatch")])
        remote = Mock()
        with self.assertRaisesRegex(RuntimeError, "AWS account mismatch"):
            drill.lifecycle(Path("."), ACCOUNT, PROJECT, run, Mock(), identity, remote)
        self.assertEqual(run.call_count, 4)
        remote.assert_not_called()

    def test_evidence_is_scoped_and_cannot_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.tf").write_text("test fixture")
            result = {"synthetic_records": 1, "encrypted": True, "objects": 1}
            record = drill.write_evidence(root, PROJECT, "a" * 40, result)
            self.assertFalse(record["eks_identity_verified"])
            self.assertTrue(record["cleanup"]["remote_absence_verified"])
            self.assertNotIn(ACCOUNT, (root / "delivery-evidence.json").read_text())
            self.assertEqual(len(record["terraform_sha256"]["main.tf"]), 64)
            with self.assertRaises(FileExistsError):
                drill.write_evidence(root, PROJECT, "a" * 40, result)

    def test_invalid_delivery_evidence_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for result in (None, {"encrypted": False},
                           {"encrypted": True, "synthetic_records": True, "objects": 1}):
                with self.subTest(result=result), self.assertRaises(RuntimeError):
                    drill.write_evidence(root, PROJECT, "a" * 40, result)
            self.assertFalse((root / "delivery-evidence.json").exists())

    def test_stage_only_committed_terraform_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            checkout = root / "checkout"
            checkout.mkdir()
            destination = root / "staged"
            destination.mkdir()

            def git(*args):
                return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()

            git("init", "-q")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            terraform = checkout / "terraform"
            terraform.mkdir()
            source = terraform / "main.tf"
            source.write_bytes(b"reviewed source")
            (terraform / ".terraform.lock.hcl").write_bytes(b"reviewed lock")
            git("add", ".")
            git("commit", "-qm", "reviewed")
            commit = git("rev-parse", "HEAD")
            source.write_bytes(b"changed working tree")
            (terraform / ".terraform.lock.hcl").write_bytes(b"changed lock")
            (terraform / "untracked.tf").write_bytes(b"unreviewed override")
            hashes = drill.stage_committed_terraform(checkout, commit, destination)
            self.assertEqual(hashes, {
                "main.tf": hashlib.sha256(b"reviewed source").hexdigest(),
                ".terraform.lock.hcl": hashlib.sha256(b"reviewed lock").hexdigest(),
            })
            self.assertEqual(drill.staged_source_hashes(destination), hashes)
            (destination / ".terraform.lock.hcl").write_bytes(b"modified lock")
            self.assertNotEqual(drill.staged_source_hashes(destination), hashes)
            (destination / ".terraform.lock.hcl").write_bytes(b"reviewed lock")
            self.assertEqual((destination / "main.tf").read_bytes(), b"reviewed source")
            self.assertEqual((destination / ".terraform.lock.hcl").read_bytes(), b"reviewed lock")
            self.assertFalse((destination / "untracked.tf").exists())
            with self.assertRaises(FileExistsError):
                drill.stage_committed_terraform(checkout, commit, destination)

    def test_reject_committed_terraform_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = root / "staged"
            destination.mkdir()

            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

            git("init", "-q")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            (root / "terraform").mkdir()
            (root / "terraform/main.tf").symlink_to("/outside")
            git("add", "terraform")
            git("commit", "-qm", "invalid source")
            with self.assertRaisesRegex(RuntimeError, "non-regular Terraform source"):
                drill.stage_committed_terraform(root, git("rev-parse", "HEAD"), destination)
            self.assertEqual(list(destination.iterdir()), [])

    def test_reject_non_disposable_project(self):
        run = Mock()
        with self.assertRaisesRegex(RuntimeError, "invalid disposable project"):
            drill.lifecycle(Path("."), ACCOUNT, "production", run, Mock())
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
