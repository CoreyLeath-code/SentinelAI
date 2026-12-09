#!/usr/bin/env python3
"""Opt-in disposable AWS delivery drill. Never invoked by normal CI."""
import argparse
import base64
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid


def run(args, env, cwd, timeout=60):
    return subprocess.check_output(
        args, cwd=cwd, env=env, timeout=timeout, text=True
    ).strip()


def aws_json(args, env, cwd):
    return json.loads(run(["aws", "--no-cli-pager", "--output", "json",
                           *args], env, cwd))


def require_account(account, env, cwd):
    actual = aws_json(["sts", "get-caller-identity"], env, cwd)["Account"]
    if actual != account:
        raise RuntimeError("AWS account differs from approved sandbox account")


def validate_plan(plan):
    for change in plan.get("resource_changes", []):
        actions = change["change"]["actions"]
        if actions not in (["create"], ["read"], ["no-op"]):
            raise RuntimeError("Disposable plan contains an update or deletion")
        if change["mode"] == "managed" and actions != ["create"]:
            raise RuntimeError("Disposable plan is not create-only")


def require_absent(args, expected_error, env, cwd):
    result = subprocess.run(["aws", "--no-cli-pager", *args], env=env,
                            cwd=cwd, timeout=60, capture_output=True, text=True,
                            check=False)
    if result.returncode == 0 or expected_error not in result.stderr:
        raise RuntimeError("Cloud cleanup could not be confirmed: " + args[0])


def contains_marker(path, marker):
    with gzip.open(path, "rb") as stream:
        body = stream.read(1_048_577)
    if len(body) > 1_048_576:
        raise RuntimeError("Unexpected decompressed object size")
    return any(line == marker for line in body.splitlines())


def wait_for_delivery(bucket, marker, env, cwd):
    deadline = time.monotonic() + 480
    while time.monotonic() < deadline:
        listing = aws_json(["s3api", "list-objects-v2", "--bucket", bucket,
                            "--prefix", "inference/", "--max-keys", "10",
                            "--no-paginate"], env, cwd)
        if listing.get("IsTruncated"):
            raise RuntimeError("Unexpected object count in disposable bucket")
        for item in listing.get("Contents", []):
            if item["Size"] > 1_048_576:
                raise RuntimeError("Unexpected compressed object size")
            key = item["Key"]
            head = aws_json(["s3api", "head-object", "--bucket", bucket,
                             "--key", key], env, cwd)
            if head.get("ServerSideEncryption") != "AES256":
                raise RuntimeError("Delivered object is not SSE-S3 encrypted")
            target = cwd / "delivery.gz"
            run(["aws", "--no-cli-pager", "s3api", "get-object", "--bucket",
                 bucket, "--key", key, str(target)], env, cwd)
            if contains_marker(target, marker):
                return
        time.sleep(10)
    raise RuntimeError("Timed out waiting for exact synthetic NDJSON marker")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True, help="Approved sandbox account ID")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--allow-billable-sandbox", action="store_true")
    args = parser.parse_args()
    if not args.allow_billable_sandbox:
        parser.error("Explicit billable sandbox approval is required")
    if len(args.account) != 12 or not args.account.isascii() or not args.account.isdigit():
        parser.error("Account must be a 12-digit AWS account ID")
    return args


def main():
    args = parse_args()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("TF_") and not k.startswith("AWS_ENDPOINT_URL")}
    env.update(AWS_REGION=args.region, AWS_DEFAULT_REGION=args.region,
               AWS_RETRY_MODE="standard", AWS_MAX_ATTEMPTS="3",
               AWS_PAGER="", TF_IN_AUTOMATION="1", TF_INPUT="0")
    require_account(args.account, env, Path.cwd())
    project = "sentinel-smoke-" + uuid.uuid4().hex[:12]
    bucket = project + "-" + args.account + "-" + args.region
    if len(bucket) > 63:
        raise RuntimeError("Generated bucket name is too long")
    cwd = Path(tempfile.mkdtemp(prefix=project + "-"))
    print(f"Disposable Terraform state and recovery directory: {cwd}", flush=True)
    source = Path(__file__).resolve().parents[1] / "terraform"
    for file in source.glob("*.tf"):
        shutil.copy2(file, cwd)
    if (source / ".terraform.lock.hcl").exists():
        shutil.copy2(source / ".terraform.lock.hcl", cwd)
    variables = {"project_name": project, "aws_region": args.region,
                 "telemetry_bucket_name": bucket, "telemetry_retention_days": 1,
                 "telemetry_bucket_force_destroy": True, "eks_workload_identity": None}
    (cwd / "terraform.tfvars.json").write_text(json.dumps(variables), encoding="utf-8")
    run(["terraform", "init", "-backend=false", "-input=false"], env, cwd, 300)
    run(["terraform", "plan", "-input=false", "-out=smoke.tfplan"], env, cwd, 300)
    validate_plan(json.loads(run(["terraform", "show", "-json", "smoke.tfplan"], env, cwd)))
    require_account(args.account, env, cwd)
    try:
        run(["terraform", "apply", "-input=false", "smoke.tfplan"], env, cwd, 600)
        stream = project + "-telemetry"
        description = aws_json(["firehose", "describe-delivery-stream",
                                "--delivery-stream-name", stream], env, cwd)
        details = description["DeliveryStreamDescription"]
        if details["DeliveryStreamStatus"] != "ACTIVE":
            raise RuntimeError("Firehose stream is not active")
        if details["DeliveryStreamEncryptionConfiguration"]["Status"] != "ENABLED":
            raise RuntimeError("Firehose encryption is not enabled")
        marker = json.dumps({"synthetic": True, "run_id": project},
                            separators=(",", ":")).encode("ascii")
        payload = cwd / "marker.ndjson"
        payload.write_bytes(marker + b"\n")
        result = aws_json(["firehose", "put-record", "--cli-binary-format", "base64",
                           "--delivery-stream-name", stream,
                           "--record", json.dumps({"Data": base64.b64encode(
                               payload.read_bytes()).decode("ascii")})], env, cwd)
        if not result.get("RecordId"):
            raise RuntimeError("Firehose did not acknowledge the record")
        wait_for_delivery(bucket, marker, env, cwd)
        print("PASS: exact synthetic marker delivered in encrypted GZIP S3 object")
    finally:
        print("Attempting disposable resource cleanup", flush=True)
        require_account(args.account, env, cwd)
        run(["terraform", "destroy", "-input=false", "-auto-approve"], env, cwd, 900)
        remaining = run(["terraform", "state", "list"], env, cwd)
        if any(not line.startswith("data.") for line in remaining.splitlines()):
            raise RuntimeError("Managed resources remain in disposable state")
        require_absent(["firehose", "describe-delivery-stream",
                        "--delivery-stream-name", project + "-telemetry"],
                       "(ResourceNotFoundException)", env, cwd)
        require_absent(["s3api", "head-bucket", "--bucket", bucket],
                       "(404)", env, cwd)
        print("PASS: destroy completed, managed state empty, stream and bucket absent")
    print("Drill complete. Retain the recovery directory until cloud inventory is reviewed.")


if __name__ == "__main__":
    main()
