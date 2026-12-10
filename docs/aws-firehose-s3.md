# Amazon Data Firehose + S3 telemetry path

SentinelAI can optionally mirror accepted inference telemetry from the Go ingestion service to Amazon Data Firehose. Firehose buffers the records and delivers GZIP-compressed newline-delimited JSON (NDJSON) objects to a private S3 telemetry bucket.

This AWS path is **optional**. Local Docker Compose keeps `FIREHOSE_ENABLED=false`, so PostgreSQL remains the default local persistence path and no AWS account is required for development.

## Architecture

```mermaid
flowchart LR
    Client[Model / application] --> Gateway[NGINX ingestion gateway]
    Gateway --> Go[Go ingestion replicas]
    Go --> DB[(PostgreSQL / Snowflake path)]
    Go -. bounded fail-open mirror .-> Queue[In-memory Firehose queue]
    Queue --> Firehose[Amazon Data Firehose]
    Firehose --> S3[(Amazon S3 telemetry lake)]
    Firehose --> CW[CloudWatch delivery logs]
```

The Firehose mirror intentionally does not participate in `/ready`. A temporary AWS failure increments `ingestion_firehose_records_total{status="error"}` and is logged, while the primary ingestion response continues to reflect the primary warehouse write. If the bounded queue fills, records are dropped from the mirror and counted with `status="dropped"` rather than allowing telemetry backpressure to take down ingestion.

## Provision the AWS resources

Prerequisites:

- Terraform 1.7+
- AWS credentials available through the standard AWS credential chain
- Permission to create S3, Firehose, CloudWatch Logs, IAM policy/role, and ECR resources

```bash
cd terraform
terraform init
terraform fmt -check
terraform validate
terraform plan
terraform apply
```

The default configuration creates:

- a private, versioned S3 bucket with SSE-S3 encryption, bucket-owner-enforced ownership, all four public-access blocks and a policy denying insecure transport;
- a 30-day telemetry lifecycle policy and seven-day abandoned multipart upload cleanup;
- an Amazon Data Firehose direct-PUT delivery stream named `sentinelai-telemetry`, encrypted at rest with an AWS-owned key;
- 60-second / 5-MiB buffering with GZIP compression;
- time-partitioned S3 keys under `inference/year=.../month=.../day=.../hour=.../`;
- a CloudWatch log group for Firehose delivery errors;
- a Firehose service role restricted to the telemetry bucket metadata, `inference/*` and `errors/*` objects, and the exact S3Delivery log stream;
- a separate `sentinelai-firehose-writer` IAM policy granting `PutRecord` and `PutRecordBatch` to the SentinelAI workload;
- the existing SentinelAI ECR repository, now defined in a valid Terraform `.tf` file.

Use `terraform output` after apply to retrieve the generated S3 bucket name, stream ARN, stream name, and writer-policy ARN.

## Give the ingestion workload permission

Do not put long-lived AWS access keys in the repository. Attach the Terraform output `firehose_writer_policy_arn` to the workload identity used by SentinelAI. On EKS, the intended production pattern is an IAM role associated with the ingestion service account (IRSA / EKS workload identity).

For local development against a real AWS account, the AWS SDK for Go v2 uses its normal credential provider chain. Keep credentials outside the repo.

## Enable the mirror

```bash
export FIREHOSE_ENABLED=true
export FIREHOSE_DELIVERY_STREAM=sentinelai-telemetry
export FIREHOSE_QUEUE_SIZE=1000
export AWS_REGION=us-east-1
```

Then start SentinelAI and send a normal inference log:

```bash
curl -X POST http://localhost:8080/log \
  -H "Content-Type: application/json" \
  -d '{"model_id":"demo","model_version":"v1","latency_ms":120,"tokens_in":32,"tokens_out":64,"status":"ok"}'
```

The producer appends a newline to every JSON record before `PutRecord`. That keeps individual events parseable after Firehose concatenates buffered records into S3 objects.

## Observability

The ingestion service exports:

```text
ingestion_firehose_records_total{status="queued"}
ingestion_firehose_records_total{status="delivered"}
ingestion_firehose_records_total{status="error"}
ingestion_firehose_records_total{status="dropped"}
```

CloudWatch delivery logs cover the managed Firehose-to-S3 leg. Application metrics cover the producer-side queue and `PutRecord` result.

## Failure semantics

This feature is a telemetry mirror, not a transactional dual-write guarantee. The in-memory queue is intentionally bounded and is not persisted across process termination. AWS SDK retries may also produce duplicate Firehose records in some failure scenarios. Consumers should therefore treat the S3 telemetry dataset as at-least-once/best-effort observability data and use stable event identifiers if strict de-duplication is later required.

## Cost control

Firehose, S3, CloudWatch Logs, and related data transfer can incur AWS charges. The default 30-day S3 expiration and 14-day CloudWatch log retention are intended to keep a portfolio/dev deployment bounded. Review the Terraform plan and AWS pricing before leaving the stack running.


## Offline security acceptance

CI uses Terraform's mocked AWS provider to inspect the actual generated policies and resource settings, not deploy infrastructure. Run locally with Terraform 1.7 or later:

```bash
cd terraform
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test -test-directory=tests
```

The security contracts check public-access blocks, bucket ownership, versioning, SSE-S3, direct-PUT Firehose encryption, TLS-only S3 requests, scoped delivery and producer permissions, service trust and lifecycle limits. They also reject invalid project names and retention settings. The default bucket cannot be force-destroyed; an operator can explicitly opt in for a disposable deployment, never for production data. The Firehose role retains the AWS-documented bucket metadata and delivery actions, including GetObject scoped to the delivery prefixes, and trusts only the Firehose service principal. See [AWS Firehose access controls](https://docs.aws.amazon.com/firehose/latest/dev/controlling-access.html). A mocked Terraform apply is not a live IAM evaluation or delivery test. Review the real plan, existing bucket-policy ownership and retention changes before applying to an existing deployment. These settings do not replace account-level controls, a verified workload identity, customer-managed KMS policy where required, or a live encrypted delivery and cleanup rehearsal.

The producer policy remains separate from the workload role. Attach it only to a dedicated, reviewed identity with no unrelated grants; the optional EKS worker role below supplies scoped OIDC trust. A real STS assumption and delivery exercise are still required. Ordinary CI has no AWS credential requirement and does not provision billable resources.


## Optional EKS outbox worker identity

For an existing commercial AWS EKS cluster with an IAM OIDC provider in the same account, set the Terraform eks_workload_identity object to its provider ARN and the exact worker namespace. Terraform creates a role trusting only the specified provider, audience sts.amazonaws.com and subject system:serviceaccount:<namespace>:sentinel-outbox-worker. The role attaches only the designated Firehose publisher policy. The default null input creates no identity. Review actual account, issuer, namespace and stream before applying.

After separately provisioning the database worker role, verified TLS connection secret and CA secret, render the optional helm/sentinel-outbox chart using the outbox_irsa_role_arn Terraform output, immutable ingestion image digest, region and stream name. Provide approved host-only database and private STS/Firehose endpoint CIDRs, and ensure private endpoint DNS resolves correctly. The chart uses a dedicated annotated ServiceAccount, one restricted worker Deployment and a deny-ingress NetworkPolicy allowing only DNS, PostgreSQL and HTTPS to explicit endpoints. It disables metadata credential lookup and does not inject AWS access keys. The EKS IRSA admission webhook must inject the projected web identity token and role environment; verify this in the real cluster. Install separately from the core chart; capture remains disabled in the default core deployment. Do not enable capture until the worker and destination have been validated. Keep namespace creation/label permissions restricted.

The offline contracts validate the role trust and rendered worker configuration; they do not prove successful STS assumption, private endpoint connectivity or actual Firehose delivery. No AWS resources are created by ordinary CI. Live opt-in delivery, cleanup verification and measured performance remain separate acceptance gates.


## Explicitly opted-in disposable AWS delivery rehearsal

This command is intentionally not called by ordinary CI. Use a dedicated sandbox AWS account, short-lived credentials, a reviewed checkout, AWS CLI v2 and Terraform 1.13.3. Obtain explicit cost approval, configure an account budget and review service quotas before executing. The test creates a fresh random-named stack in us-east-1 (including the existing module's ECR repository); it checks the caller account and a create-only allowlisted plan of 14 resources, and publishes one small synthetic record. It accepts only the generated destination bucket and stream. No production event, existing Terraform state, shared bucket or existing EKS role is used.

```bash
python3 scripts/drill_aws_delivery.py \
  --account YOUR_12_DIGIT_SANDBOX_ACCOUNT_ID \
  --work-directory /protected/new-smoke-state-directory \
  --accept-aws-charges
```

The harness checks active direct-PUT stream encryption, the encrypted PutRecord response, destination and GZIP format, S3 SSE-S3 metadata and exact synthetic record contents. It bounds object count and decompressed size, polling to five minutes (individual CLI calls have separate timeouts), and Terraform operations with explicit deadlines. AWS service fees, retries, delayed delivery and failed cleanup are not a guaranteed dollar cap. Do not run unattended or against an account containing production resources.

After apply starts, the harness attempts Terraform destroy in a finally block and checks for an empty Terraform state, including on delivery or partial apply failure. It rechecks the AWS account before apply and destroy and separately requires explicit not-found responses for the unique stream and bucket; permission failures do not count as deletion. Force-destroy is enabled only for the newly planned disposable bucket; no existing state is reused. The local directory is deliberately retained even on success. If cleanup fails or the process is interrupted, inspect its state and the AWS console in the verified account, retry the reviewed destroy command using the original project and variables, and independently confirm that the stream, bucket (including versions), IAM roles/policies, log group and ECR repository are absent. Retain the state until verification, and protect it as sensitive data. An empty Terraform state is not independent proof that every remote resource is gone. Never delete unfamiliar resources to recover a failed test.

The offline tests exercise the plan guard, encryption/payload checks, successful and failed delivery cleanup and partial-apply cleanup without AWS credentials. They do not execute a real deployment, evaluate real IAM enforcement, prove EKS token assumption or verify remote deletion. Record real cloud results separately only after authorized execution.

## Extended disposable cleanup verification

The follow-up checks all named planned resources against the disposable project before apply, preserves a checked-in provider lockfile when present, and requires independent absence checks for the Firehose stream, S3 bucket, ECR repository, IAM delivery role, writer policy and CloudWatch log group after destroy. Attached inline policies and child log streams are covered by parent resource absence. The log group listing must not be truncated; permission errors never count as cleanup. These checks require corresponding read permissions in the reviewed sandbox identity. Offline regression tests exercise unexpected resource names, access denial and incomplete log inventory. No live AWS execution has occurred; real EKS token assumption and approved sandbox delivery remain Phase 5 gates.

## Live acceptance evidence bundle

The rehearsal now requires a clean tracked source checkout and writes `delivery-evidence.json` in the protected work directory only after encrypted delivery, Terraform state cleanup and independent remote absence checks all succeed. It includes the source commit, hashes of Terraform files, scope, timestamp and bounded synthetic delivery counts, without the account ID, credentials or Terraform state. Retain and review this evidence with the authorized operator's approval; a JSON file is not an independent attestation and cannot establish a live run by itself. The record explicitly sets `eks_identity_verified` to false. A separate approved EKS workload identity rehearsal must verify the actual worker service account, injected identity, STS assumed-role ARN, private connectivity and scoped delivery; do not mark Phase 5 complete from this disposable direct-PUT test alone. No live AWS command is added to ordinary CI.

## Explicit EKS runtime identity probe

After deploying the reviewed immutable ingestion image to an authorized sandbox EKS cluster, an operator with narrowly scoped pod exec permission can verify the injected web identity without creating resources or writing telemetry:

```bash
kubectl --context APPROVED_CONTEXT -n APPROVED_NAMESPACE exec deployment/sentinel-outbox-worker -c worker -- /app/sentinel-ingestion irsa-identity-check EXPECTED_IAM_ROLE_ARN
```

Confirm the context, namespace, deployment image digest and expected role from the reviewed Terraform output first. The command rejects missing EKS token injection, alternate static/container credentials and mismatched role configuration; it explicitly uses the injected web identity provider to assume the expected role and calls STS GetCallerIdentity with a bounded deadline. It validates the returned account and assumed-role ARN. It never prints tokens, credentials or AWS error bodies. A successful exit is evidence of the tested workload's STS identity only, not proof of Firehose publishing, private endpoint isolation or cloud cleanup. Collect the result, exact image digest and separately authorized delivery evidence in the operator acceptance record. Ordinary CI uses mocked identity responses; it does not execute STS or create AWS resources.

### Offline delivery evidence integrity check

From the reviewed checkout, run `python3 -m scripts.verify_cloud_evidence /protected/run/delivery-evidence.json --commit APPROVED_COMMIT`. The verifier checks exact Terraform file hashes from the Git commit (not the mutable worktree), scope, timestamp, encrypted delivery counts and both cleanup confirmations. It rejects claims that direct PUT proves EKS identity. This verifies consistency only; the operator must independently corroborate the live execution, approval, workload identity, private connectivity and delivery. Never commit protected state or credentials. No live execution is added to CI.

## Committed-source staging before live rehearsal

The rehearsal stages Terraform configuration directly from regular Git blobs at the reviewed HEAD commit, rather than copying mutable local Terraform files. Untracked or ignored overrides and local lockfiles are never copied, committed symlinks and unsupported Terraform JSON configuration are rejected, and a committed provider lockfile is copied when present. After successful delivery and cleanup, the harness compares staged Terraform source hashes with those taken before provisioning and refuses to write acceptance evidence if the configuration changed. The current repository has no committed provider lockfile; provider resolution must still be reviewed before any real apply. These checks improve source integrity but do not authenticate operator claims or authorize AWS charges. CI exercises staging in a temporary Git repository without contacting AWS.

## Provider version and lockfile review

The [main Terraform validation](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48457668679/job/148849776950) installed HashiCorp AWS provider 6.75.0 with signature verification and passed all seven mocked Terraform tests. Pin that exact version and retain the generated lockfile from a successful validation run as the `validated-terraform-provider-lock` artifact. Review its provider address, version and signed registry checksums; commit the actual generated lockfile in a follow-up PR, never invent hashes. The live rehearsal refuses to proceed without a committed lockfile and uses `terraform init -lockfile=readonly`. CI uses readonly mode once the lockfile is committed. Registry access for provider installation is not live AWS execution. The lockfile still requires review and successful validation before actual sandbox apply; cost approval, live delivery, EKS identity and cleanup are separate mandatory gates.

### Final provider lock evidence

The [successful PR #193 Terraform validation](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48458217044/job/148851659885) generated the `validated-terraform-provider-lock` artifact ([artifact 16360605512](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48458217044/artifacts/16360605512)). The follow-up commits the downloaded lockfile verbatim, including the exact provider version and registry package checksums; no checksum was invented. Fresh CI must initialize it in readonly mode and repeat the mocked provider contracts. The rehearsal now includes the lockfile in its source hash set, compares it after cleanup, and the offline evidence verifier compares it to the approved Git commit. Evidence from an older configuration without the matching committed lock cannot satisfy the final source consistency check. No live AWS or EKS execution is implied.
