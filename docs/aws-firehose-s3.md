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


## Opt-in disposable AWS delivery drill

**Not executed by normal CI.** Use a dedicated non-production AWS account,
short-lived authorized credentials and an approved budget. The operator
must first review the Terraform resources and account-level cost controls;
the harness bounds workload and time, not the AWS invoice. It provisions
a unique copy of the telemetry stack (including ECR and IAM resources),
sends exactly one synthetic NDJSON record, and attempts destruction even
if delivery fails. Never point it at an existing stack or production account.

Prerequisites: Python 3.10+, AWS CLI v2, Terraform 1.7+, configured AWS
credentials, permission to provision and destroy the reference stack and
inspect its delivery objects, and access to the public provider registry.

From the repository root:

```bash
python3 -m unittest scripts.test_firehose_live_smoke
python3 scripts/firehose_live_smoke.py --account YOUR_SANDBOX_ACCOUNT_ID --region us-east-1 --allow-billable-sandbox
```

The harness checks the account before provisioning and cleanup, uses a fresh
local state directory and random resource names, rejects non-create changes
in the initial plan, checks Firehose encryption and waits up to approximately
eight minutes (plus bounded CLI calls) for the exact marker in a GZIP S3
object with AES256 server-side encryption. It uses no customer data. Terraform
operations have separate time limits; cleanup runs in a finally block and
checks empty managed state, stream absence and bucket absence. An unexpected
AWS response or missing evidence fails the drill. It does not test IRSA
assumption, the Go application's full outbox path or sustained throughput.

**Recovery:** record the printed recovery directory. If cleanup fails, is
interrupted, or credentials expire, restore the same approved account identity,
enter that directory and run `terraform plan -destroy` followed by a reviewed
`terraform destroy`. Never delete the local state or switch accounts until
cleanup is verified. Inspect the account inventory for the unique
sentinel-smoke prefix (including ECR, IAM and CloudWatch), since empty local
state alone cannot prove that no orphan was created. SIGKILL, machine loss
and partial provider failures can bypass automated cleanup; use an independent
sandbox resource and billing review. Do not share state or credentials.

Record the tested commit, region, date, approved budget, marker/encryption
result, cleanup result and independent inventory review in the release
evidence. Until an authorized operator executes and verifies this drill,
the Phase 5 live cloud gate remains open.
