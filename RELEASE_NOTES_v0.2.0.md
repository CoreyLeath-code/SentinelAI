# SentinelAI v0.2.0 — planned reference release

**Status: candidate documentation, not a published release.** This version targets the repository's reproducible reference deployment. It does not certify live production, EKS, Snowflake, model accuracy or an always-on staging environment. The actual release workflow must pass the roadmap, exact-source CI, enforcing scans, immutable image promotion and digest-based runtime gates.

## Major changes

- Drift contract v2: strict validation, normalization and deterministic smoothing; native/reference parity, execution limits and explicit contract version.
- Ingestion: authenticated service boundaries, stable event IDs, idempotent accepted writes, tracked schema migrations, bounded outbox and recovery/retention procedures.
- Operations: versioned baselines, persistent incidents and operator audit, alert delivery and recovery, private metrics, Grafana dashboards and SLO rules.
- Security: restricted application containers, pinned workflow actions, optional verified TLS and segmented networks, dedicated warehouse roles, dashboard backend mutual TLS and image vulnerability inventories. Combined mTLS validation is not assumed from implementation alone.
- Deployment: disposable Kubernetes rollout/rollback and Calico tests, backup/restore and migration-ledger checks, mocked Terraform policy tests and opt-in cloud rehearsal. Actual EKS identity and encrypted Firehose delivery still require approved live validation.
- Release: exact scanned candidate archives for four applications, SBOMs, image and source identifiers, digest verification and no-rebuild candidate/published stack smoke tooling.

## Compatibility and upgrade

Do not reuse legacy unauthenticated clients, untracked warehouse volumes, or v0.1.x statistical thresholds without evaluating contract v2. Follow [deployment acceptance](docs/deployment-acceptance.md), [migration ledger](docs/postgres-migrations.md) and [encrypted segmented profile](docs/encrypted-segmented-profile.md). Generate separate service and gateway credentials, use reviewed trust roots, validate network scope and exercise a disposable restore before upgrading. Refer to the [roadmap](PRODUCTION_ROADMAP.md) for the exact acceptance boundary.

## Historical verified reference evidence

The [full-duration CI soak](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48251012282/job/148121118332) accepted and persisted 180,000 unique events over 30 minutes at 100 offered events/s, with p95 1.091 ms and no missing or duplicate events on its documented reference runner. [Go coverage](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48251012449/job/148121119778) passed the 80% aggregate gate at 82.83% in the historical tested commit. Native C++ line coverage was 96.58% in the [recorded test](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48199394548/job/147947504312). The [synthetic quality evaluation](docs/drift-quality-evaluation.md#verified-fixed-threshold-evaluation) reported F1 87.46%, 54 false positives, 65 false negatives and zero native/reference disagreements. These are historical, scoped tests, not measurements of the final release commit, operational accuracy or production SLOs. Consult fresh exact-source CI evidence at promotion.

## Unresolved acceptance

The [merged PR #188 enforcing scan run](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824626) reports zero HIGH and zero CRITICAL findings across all four reference application images, including the migrated Alpine dashboard. The [exact four-image candidate workflow](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48450824627) independently reported zero HIGH/CRITICAL in the scanned candidate archives and passed the no-rebuild smoke. Counts are per-image findings, not distinct CVE counts. These results describe the tested PR source; fresh final exact-source gates remain mandatory. No exceptions are granted. Exact-source workflow success, final candidate and published image smoke, and the release evidence record are required before publication. The maintainer has scoped v0.2.0 to the validated reference deployment; live AWS/EKS delivery, identity and cleanup and Snowflake certification are deferred and unverified. Keep optional cloud paths disabled until separately authorized and validated. Supporting infrastructure images and deployment-specific privacy, availability and capacity are separate acceptance concerns.

## Release artifacts and rollback

When authorized and all gates pass, inspect the release's source archive and checksum, four application image manifests with immutable digests, vulnerability inventories, SBOMs and workflow evidence. Use the [promotion and rollback runbook](docs/release-promotion-rollback.md), not a moving tag. No v0.2.0 image digest or publication date is asserted in these candidate notes.
