"""Explicitly opt-in, disposable Firehose/S3 smoke test; never run in ordinary CI."""
import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
REGION = "us-east-1"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def command(args, directory, timeout):
    env = dict(os.environ, AWS_PAGER="", AWS_MAX_ATTEMPTS="2",
               TF_IN_AUTOMATION="1", TF_INPUT="0")
    # Do not allow ambient CLI arguments to alter the reviewed Terraform plan.
    env = {key: value for key, value in env.items() if not key.startswith(("TF_CLI_ARGS", "TF_VAR_", "AWS_ENDPOINT_URL"))}
    return subprocess.check_output(args, cwd=directory, env=env, text=True, timeout=timeout, stderr=subprocess.PIPE)


def aws(directory, *args):
    return json.loads(command(
        ["aws", "--region", REGION, "--no-cli-pager", "--output", "json",
         "--cli-connect-timeout", "10", "--cli-read-timeout", "20", *args],
        directory, 60,
    ))


def verify_stream(description, stream, bucket, account):
    require(description["DeliveryStreamARN"] == (
        f"arn:aws:firehose:{REGION}:{account}:deliverystream/{stream}"
    ), "unexpected delivery stream identity")
    require(description["DeliveryStreamStatus"] == "ACTIVE", "stream is not active")
    require(description["DeliveryStreamType"] == "DirectPut", "not a direct PUT stream")
    require(description["DeliveryStreamEncryptionConfiguration"]["Status"] == "ENABLED",
            "stream encryption is not enabled")
    destinations = description["Destinations"]
    require(len(destinations) == 1, "unexpected delivery destinations")
    destination = destinations[0]["ExtendedS3DestinationDescription"]
    require(destination["BucketARN"] == "arn:aws:s3:::" + bucket, "unexpected destination bucket")
    require(destination["Prefix"].startswith("inference/"), "unexpected delivery prefix")
    require(destination["CompressionFormat"] == "GZIP", "unexpected compression")


def verify_payload(path, expected):
    # Bound expanded content, including malformed or unexpectedly large objects.
    with gzip.open(path, "rb") as handle:
        raw = handle.read(65537)
    require(len(raw) <= 65536, "expanded object exceeds smoke test limit")
    records = [json.loads(line) for line in raw.splitlines()]
    require(records and all(record == expected for record in records),
            "unexpected record in isolated smoke object")
    return len(records)


def delivery(directory, account, project, call=aws, clock=time.monotonic, sleep=time.sleep):
    stream = project + "-telemetry"
    bucket = f"{project}-telemetry-{account}-{REGION}"
    description = call(directory, "firehose", "describe-delivery-stream",
                       "--delivery-stream-name", stream)["DeliveryStreamDescription"]
    verify_stream(description, stream, bucket, account)
    owner = ("--expected-bucket-owner", account)
    initial = call(directory, "s3api", "list-objects-v2", "--bucket", bucket, *owner,
                   "--max-items", "10")
    require(not initial.get("Contents") and not initial.get("NextToken"), "bucket is not empty")
    record = {"event_id": project, "model_id": "synthetic-smoke", "status": "ok"}
    payload = base64.b64encode((json.dumps(record) + "\n").encode()).decode()
    response = call(directory, "firehose", "put-record", "--delivery-stream-name", stream,
                    "--record", json.dumps({"Data": payload}), "--cli-binary-format", "base64")
    require(response.get("RecordId") and response.get("Encrypted") is True,
            "Firehose did not acknowledge an encrypted record")
    deadline = clock() + 300
    while clock() < deadline:
        listing = call(directory, "s3api", "list-objects-v2", "--bucket", bucket, *owner,
                       "--prefix", "inference/", "--max-items", "10")
        objects = listing.get("Contents", [])
        require(not listing.get("NextToken") and len(objects) <= 10, "unexpected object count")
        if objects:
            count = 0
            for entry in objects:
                require(0 < entry["Size"] <= 65536, "unexpected object size")
                key = entry["Key"]
                head = call(directory, "s3api", "head-object", "--bucket", bucket,
                            "--key", key, *owner)
                require(head.get("ServerSideEncryption") == "AES256", "S3 SSE-S3 missing")
                path = directory / "smoke-object.gz"
                call(directory, "s3api", "get-object", "--bucket", bucket,
                     "--key", key, *owner, str(path))
                count += verify_payload(path, record)
                path.unlink()
            require(count >= 1, "record not delivered")
            print(json.dumps({"result": "delivered", "synthetic_records": count,
                              "encrypted": True, "objects": len(objects)}), flush=True)
            return {"synthetic_records": count, "encrypted": True, "objects": len(objects)}
        sleep(10)
    raise RuntimeError("delivery polling deadline exceeded")


EXPECTED_RESOURCES = {
    "aws_s3_bucket.sentinel_logs",
    "aws_s3_bucket_public_access_block.sentinel_logs",
    "aws_s3_bucket_ownership_controls.sentinel_logs",
    "aws_s3_bucket_versioning.sentinel_logs",
    "aws_s3_bucket_server_side_encryption_configuration.sentinel_logs",
    "aws_s3_bucket_lifecycle_configuration.sentinel_logs",
    "aws_s3_bucket_policy.transport",
    "aws_ecr_repository.sentinel_repo",
    "aws_cloudwatch_log_group.firehose",
    "aws_cloudwatch_log_stream.firehose",
    "aws_iam_role.firehose",
    "aws_iam_role_policy.firehose_delivery",
    "aws_iam_policy.firehose_writer",
    "aws_kinesis_firehose_delivery_stream.sentinel_telemetry",
}


def verify_plan(plan, account, project):
    resources = {item["address"]: item["change"] for item in plan["resource_changes"]
                 if item["mode"] == "managed"}
    require(set(resources) == EXPECTED_RESOURCES, "unexpected planned resources")
    require(all(change["actions"] == ["create"] for change in resources.values()),
            "only new resources may be created")
    bucket = resources["aws_s3_bucket.sentinel_logs"]["after"]
    require(bucket["bucket"] == f"{project}-telemetry-{account}-{REGION}",
            "planned bucket identity mismatch")
    require(bucket["force_destroy"] is True, "disposable bucket cleanup not enabled")
    stream = resources["aws_kinesis_firehose_delivery_stream.sentinel_telemetry"]["after"]
    require(stream["name"] == project + "-telemetry", "planned stream identity mismatch")
    expected_names = {
        "aws_ecr_repository.sentinel_repo": project + "-repo",
        "aws_iam_role.firehose": project + "-firehose-delivery",
        "aws_iam_role_policy.firehose_delivery": project + "-firehose-delivery",
        "aws_iam_policy.firehose_writer": project + "-firehose-writer",
        "aws_cloudwatch_log_group.firehose": "/aws/firehose/" + project + "-telemetry",
        "aws_cloudwatch_log_stream.firehose": "S3Delivery",
    }
    for address, name in expected_names.items():
        require(resources[address]["after"].get("name") == name,
                "unexpected planned resource name: " + address)


def verify_account(directory, account):
    require(aws(directory, "sts", "get-caller-identity")["Account"] == account,
            "AWS account mismatch")


def verify_remote_cleanup(directory, account, project):
    stream = project + "-telemetry"
    bucket = f"{project}-telemetry-{account}-{REGION}"
    checks = (
        (("firehose", "describe-delivery-stream", "--delivery-stream-name", stream),
         "(ResourceNotFoundException)"),
        (("s3api", "head-bucket", "--bucket", bucket, "--expected-bucket-owner", account),
         "(404)"),
        (("ecr", "describe-repositories", "--registry-id", account,
          "--repository-names", project + "-repo"), "(RepositoryNotFoundException)"),
        (("iam", "get-role", "--role-name", project + "-firehose-delivery"), "(NoSuchEntity)"),
        (("iam", "get-policy", "--policy-arn",
          f"arn:aws:iam::{account}:policy/{project}-firehose-writer"), "(NoSuchEntity)"),
    )
    for args, expected in checks:
        try:
            aws(directory, *args)
        except subprocess.CalledProcessError as exc:
            require(expected in (exc.stderr or ""),
                    "remote cleanup could not be verified: " + args[0])
        else:
            raise RuntimeError("remote resource still exists: " + args[0])
    log_group = "/aws/firehose/" + stream
    logs = aws(directory, "logs", "describe-log-groups", "--log-group-name-prefix",
               log_group, "--max-items", "10")
    require(not logs.get("NextToken"), "log group inventory truncated")
    require(isinstance(logs.get("logGroups"), list), "invalid log group inventory")
    require(not any(item.get("logGroupName") == log_group for item in logs["logGroups"]),
            "remote log group still exists")
    print("Confirmed absence of stream, bucket, ECR repository, IAM role/policy and log group", flush=True)


def lifecycle(directory, account, project, run=command, smoke=delivery,
              identity=verify_account, remote_cleanup=verify_remote_cleanup):
    require(re.fullmatch(r"sentinel-smoke-[0-9a-f]{12}", project), "invalid disposable project")
    variables = [
        "-var", f"project_name={project}", "-var", f"aws_region={REGION}",
        "-var", "telemetry_bucket_force_destroy=true", "-var", "telemetry_retention_days=1",
        "-var", "telemetry_bucket_name=", "-var", "eks_workload_identity=null",
    ]
    run(["terraform", "init", "-backend=false", "-input=false", "-lockfile=readonly"], directory, 180)
    run(["terraform", "plan", "-input=false", "-out=smoke.plan", *variables], directory, 180)
    verify_plan(json.loads(run(["terraform", "show", "-json", "smoke.plan"], directory, 60)), account, project)
    # Only this newly created isolated state can be destroyed. Always retain
    # the directory so an operator can recover after interrupted cleanup.
    identity(directory, account)
    try:
        run(["terraform", "apply", "-input=false", "smoke.plan"], directory, 600)
        result = smoke(directory, account, project)
    finally:
        print("Cleaning up the disposable Terraform stack", flush=True)
        try:
            identity(directory, account)
            run(["terraform", "destroy", "-auto-approve", "-input=false", *variables],
                directory, 600)
            remaining = run(["terraform", "state", "list"], directory, 60)
            require(not remaining.strip(), "resources remain in Terraform state")
            remote_cleanup(directory, account, project)
            print("Cleanup completed; Terraform state is empty", flush=True)
        except Exception:
            print(f"CLEANUP FAILED: retain and review state in {directory}", flush=True)
            raise

    return result


def staged_source_hashes(directory):
    paths = sorted(directory.glob("*.tf"))
    lock = directory / ".terraform.lock.hcl"
    if lock.is_file():
        paths.append(lock)
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def write_evidence(directory, project, source_sha, delivery_result):
    """Write only verified completion evidence, never state or credentials."""
    require(re.fullmatch(r"[a-f0-9]{40}", source_sha), "invalid source commit")
    require(isinstance(delivery_result, dict), "missing delivery evidence")
    require(delivery_result.get("encrypted") is True, "missing encrypted delivery")
    for key in ("synthetic_records", "objects"):
        value = delivery_result.get(key)
        require(type(value) is int and value > 0, "invalid delivery count")
    require(delivery_result["objects"] <= 10, "unexpected object count")
    evidence = {
        "schema_version": 1, "scope": "disposable-firehose-s3",
        "source_commit": source_sha, "region": REGION, "project": project,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "delivery": {key: delivery_result[key] for key in ("synthetic_records", "encrypted", "objects")},
        "cleanup": {"terraform_state_empty": True, "remote_absence_verified": True},
        "terraform_sha256": staged_source_hashes(directory),
        "eks_identity_verified": False,
    }
    require(bool(evidence["terraform_sha256"]), "missing Terraform source evidence")
    with (directory / "delivery-evidence.json").open("x", encoding="utf-8") as handle:
        json.dump(evidence, handle, indent=2)
        handle.write("\n")
    return evidence


def stage_committed_terraform(checkout, commit, directory):
    """Stage only regular, reviewed Git blobs, never local overrides or symlinks."""
    require(re.fullmatch(r"[a-f0-9]{40}", commit), "invalid source commit")
    tree = subprocess.check_output(
        ["git", "-C", str(checkout), "ls-tree", "-z", commit, "terraform/"],
        timeout=15,
    )
    staged = {}
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.decode("ascii").split()
        path = name.decode("utf-8")
        filename = Path(path).name
        if not (filename.endswith(".tf") or filename == ".terraform.lock.hcl"):
            require(not filename.endswith(".tf.json"), "unsupported committed Terraform JSON configuration")
            continue
        require(re.fullmatch(r"terraform/[A-Za-z0-9_.-]+", path), "unexpected Terraform source path")
        require(mode in ("100644", "100755") and kind == "blob", "non-regular Terraform source")
        require(re.fullmatch(r"[a-f0-9]{40}", oid), "invalid source object")
        staged[filename] = subprocess.check_output(
            ["git", "-C", str(checkout), "cat-file", "blob", oid], timeout=15,
        )
    require(any(name.endswith(".tf") for name in staged), "no committed Terraform source")
    for filename, data in staged.items():
        with (directory / filename).open("xb") as handle:
            handle.write(data)
    return {name: hashlib.sha256(data).hexdigest() for name, data in staged.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True, help="explicit disposable AWS account ID")
    parser.add_argument("--work-directory", required=True, type=Path)
    parser.add_argument("--accept-aws-charges", action="store_true")
    args = parser.parse_args()
    require(args.accept_aws_charges, "explicit AWS charge acceptance required")
    require(re.fullmatch(r"[0-9]{12}", args.account), "invalid account ID")
    require(not args.work_directory.exists(), "work directory must be new")
    require(not os.environ.get("TF_DATA_DIR"), "external TF_DATA_DIR is not allowed")
    require(not os.environ.get("TF_WORKSPACE"), "external TF_WORKSPACE is not allowed")
    source_sha = command(["git", "rev-parse", "HEAD"], ROOT, 10).strip()
    require(not command(["git", "status", "--porcelain", "--untracked-files=no"], ROOT, 10).strip(),
            "tracked source must be clean before live rehearsal")
    identity = aws(ROOT, "sts", "get-caller-identity")
    require(identity["Account"] == args.account, "AWS account mismatch")
    project = "sentinel-smoke-" + uuid.uuid4().hex[:12]
    directory = args.work_directory.resolve()
    os.umask(0o077)
    directory.mkdir(mode=0o700)
    expected_hashes = stage_committed_terraform(ROOT, source_sha, directory)
    require((directory / ".terraform.lock.hcl").is_file(),
            "reviewed committed Terraform provider lockfile required before live rehearsal")
    print(f"Disposable project: {project}; recovery state: {directory}", flush=True)
    result = lifecycle(directory, args.account, project)
    actual_hashes = staged_source_hashes(directory)
    require(actual_hashes == expected_hashes, "Terraform source changed during rehearsal")
    write_evidence(directory, project, source_sha, result)


if __name__ == "__main__":
    main()
