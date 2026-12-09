# Deployment and recovery acceptance (v0.2.0)

This guide defines reference deployment procedures, not a claim of a running production system. Record the exact commit, image digests, environment, operator and UTC timestamps for each acceptance run. Use synthetic data until approved otherwise.

| Environment | Install path | Required evidence |
| --- | --- | --- |
| Local development | Docker Compose; Firehose disabled | Health, authenticated requests, PostgreSQL persistence, test results |
| Private staging | [Helm staging](kubernetes-staging.md) with explicit image digests and approved network ranges | Render, server dry-run, rollout, readiness, authenticated smoke, denied network paths |
| AWS sandbox | [Disposable Firehose rehearsal](aws-firehose-s3.md#explicitly-opted-in-disposable-aws-delivery-rehearsal) | Cost approval, encrypted delivery, cleanup, independent resource inventory |
| EKS workload | Optional outbox chart and restricted IRSA, existing approved cluster | Actual STS identity, private endpoint connectivity, TLS database access, delivery evidence |
| Production | Not approved by this guide | Security/release gates, approved capacity, privacy and recovery objectives, owner sign-off |

## Install and preflight

- Verify a clean reviewed checkout and all required CI, dependency, container and release checks. Phase 2 security exceptions must not be silently waived.
- Local reference: follow the README Compose setup; use disposable database volumes and local-only ports. Never reuse test credentials elsewhere.
- Staging: follow the Helm guide to provision namespace, scoped database roles, TLS trust, immutable image digests, and network policy. Render and server-side dry-run before using the documented atomic install command. Keep endpoints private.
- Managed warehouse: apply [versioned migrations](postgres-migrations.md) only to tracked compatible databases; reconcile existing untracked databases separately.
- AWS: explicitly approve charges, verify account and region, review plan and run the disposable drill before enabling any mirror. The drill does not establish the EKS workload's effective identity.

## Upgrade and rollback

Record the deployed Helm revision, values (redacted), image digests, schema version and a tested backup before upgrading. Use the staging guide's atomic upgrade and verify all three core deployments plus authenticated persistence. Keep the previous release available by immutable digest. On failure, stop promotion, inspect readiness and bounded logs, then use the documented Helm rollback to the recorded revision. Helm rollback does not reverse database migrations. Use backward-compatible schema changes or a separately approved recovery procedure; never restore over a live warehouse. See [backup and restore](postgres-recovery.md). Record elapsed recovery time and actual data loss; compare against approved objectives rather than synthetic CI timings.

## Secrets and retention

Use environment-owned secret stores and scoped service credentials, never committed values, Terraform state or access keys. Restrict secret read/write and namespace modification. Provision verified CA trust, rotate credentials with a staged validation and revoke superseded credentials. Retain only sanitized evidence. S3 defaults to 30-day current/noncurrent lifecycle retention, CloudWatch to 14 days; the sandbox uses one-day S3 retention. Warehouse/event retention and deletion schedules must be approved for the environment; do not infer them from S3 settings. Apply [outbox retention and recovery controls](firehose-outbox.md) with explicit operator authorization; pending/dead-letter data must not be silently deleted. Backups and audit history require their own approved retention, encryption and access policy.

## Acceptance record (fill per environment)

- Environment, commit, image digests, migration version, approver and timestamps:
- Installation/upgrade/rollback and authenticated smoke results:
- Backup checksum, restore verification, elapsed recovery and measured loss:
- Secret rotation, network isolation and retention verification:
- AWS account approval, encrypted delivery, stream/bucket absence, independent IAM/ECR/CloudWatch inventory (if applicable):
- Outstanding exceptions, owner, expiry and disposition:

No empty field counts as a pass. Live AWS, EKS, Snowflake and production acceptance remain separate from disposable CI. Do not enable durable capture before validating worker and destination, and do not promote an unverified release.
