# SentinelAI production-readiness roadmap — v0.2.0

**Status:** proposed engineering promotion plan, not a production certification. Latest published release at planning time: v0.1.1 (2026-11-11). Target: v0.2.0 after implementation and validation. The existing local Compose stack is the reference deployment; Kubernetes/EKS and live AWS are separate opt-in validation environments. All boxes start unchecked; check only with a merged PR and linked test/evidence for the relevant commit.

## Baseline and verified gaps

- Existing Go ingestion, NGINX replica routing/readiness test, PostgreSQL/Snowflake path, optional best-effort Firehose mirror, C++ PSI/KS engine, Python LLM guard, Streamlit, Prometheus/Grafana, Terraform and Helm/Kubernetes files.
- The C++ engine skips zero PSI bins, accepts mismatched arrays through shortest-length loops, and silently skips parse failures. The HTTP wrapper has unbounded histogram lengths and returns subprocess stderr on failure. PSI operates on supplied weights without normalization.
- Current benchmark is a seeded Python reference; it does not establish native or service performance or real-world model quality.
- Existing release workflow builds/publishes the Go ingestion image only and uses a fixed v0.1.0 release notes path. CHANGELOG lacks a v0.1.1 section; reconcile it from the actual published release.
- Latest observed five main workflow runs succeeded, but that is not a complete release gate.

## Phase 1 — P0: Drift engine correctness and API contract

- [x] Reject empty, mismatched, negative, nonfinite, zero-total and oversized histograms at API/native boundaries; replace permissive parser with strict JSON handling.
- [x] Define normalization, deterministic zero-bin smoothing, threshold configuration and comparison semantics; version the changed statistical contract and document migration from v0.1.x.
- [x] Bound request size, native process concurrency and timeouts; return sanitized errors and add readiness checks for the native binary.
- [x] Add native/Python parity, boundary, malformed input, randomized invariant, and sanitizer tests; update reference benchmark and version evidence rather than reusing old metrics.

**Verified evidence:** [PR #90](https://github.com/CoreyLeath-code/SentinelAI/pull/90), [PR #91](https://github.com/CoreyLeath-code/SentinelAI/pull/91), [passing native/API sanitizer job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48114497275) and [passing v2 benchmark workflow with uploaded artifact](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48114497247). The artifact upload was verified; its numerical contents were not independently reviewed. Phase 1 complete at the repository CI gate, not a production deployment certification.

**Exit:** tests exercise valid and invalid vectors, zero bins, scale invariance, thresholds and native/API parity; ASan/UBSan pass; regression benchmark records commit and runtime.

## Phase 2 — P0: Secure service boundaries and supply chain

- [ ] Inventory all HTTP routes and data flows; define authentication/authorization for ingestion, drift, summaries and dashboards, preserving local development with explicit safe configuration.
- [ ] Enforce TLS at deployed ingress, fail-closed production configuration, request size/rate limits, least privilege and redacted logs. Review SSRF, prompt injection and untrusted telemetry handling.
- [ ] Scan dependencies, secrets, source and container images; pin reviewed dependencies/base images and CI actions, document exception expiry and remediation.
- [ ] Test unauthorized requests, credential absence, invalid tokens, limit behavior, and private metrics endpoints.

**Verified progress (Phase 2 remains open):** [PR #92](https://github.com/CoreyLeath-code/SentinelAI/pull/92) ingestion auth and gateway limits; [PR #93](https://github.com/CoreyLeath-code/SentinelAI/pull/93) drift/Guard auth and negative tests; [PR #94](https://github.com/CoreyLeath-code/SentinelAI/pull/94) authenticated dashboard and TLS overlay; [PR #95](https://github.com/CoreyLeath-code/SentinelAI/pull/95) restricted container runtime and SBOM inventory; [PR #96](https://github.com/CoreyLeath-code/SentinelAI/pull/96) enforcing release candidate scan policy; [PR #97](https://github.com/CoreyLeath-code/SentinelAI/pull/97) verified reduction from 198 to 144 image-level HIGH findings, zero CRITICAL in the four reference application images ([scan evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48121303793)). Ingestion reports zero HIGH/CRITICAL; three Python images still have findings. See [remediation report](docs/image-vulnerability-remediation.md). [PR #99](https://github.com/CoreyLeath-code/SentinelAI/pull/99) adds dedicated warehouse roles with passing [PostgreSQL permission contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48123751633). [PR #100](https://github.com/CoreyLeath-code/SentinelAI/pull/100) adds opt-in HTTPS API ingress with passing [TLS and private route contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48124890574). [PR #101](https://github.com/CoreyLeath-code/SentinelAI/pull/101) adds opt-in PostgreSQL verified TLS and SCRAM-only TCP with passing [database TLS contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48126636319). [PR #102](https://github.com/CoreyLeath-code/SentinelAI/pull/102) adds segmented service networks with passing [combined secure deployment contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48127518254). [PR #103](https://github.com/CoreyLeath-code/SentinelAI/pull/103) adds Guard telemetry minimization, upstream limits and output redaction with passing [CI contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48129423061). Remaining route inventory, internal HTTP transport security, per-port network policy, workflow pins, exact image promotion and unresolved image findings prevent Phase 2 sign-off.

**Exit:** no unresolved exploitable critical/high findings without explicit time-bounded acceptance; negative auth tests pass; documented threat model and secret rotation.

## Phase 3 — P0: Ingestion, persistence and resilience

Phase 3 implementation may proceed in parallel with unresolved Phase 2 release blockers. No Phase 2 acceptance waiver is granted. [PR #105](https://github.com/CoreyLeath-code/SentinelAI/pull/105) restored the dedicated schema workflow ([both named tests passed](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48131564898)); [layered and merged filesystem scans](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48131565056) still report 144 HIGH image-level findings and zero CRITICAL. The setuptools discrepancy remains unresolved.

- [x] Introduce stable event IDs, idempotent writes and schema migrations with compatibility and rollback guidance.
- [x] Define bounded connection pools, retry budgets, graceful shutdown, warehouse failure and backpressure semantics; verify PostgreSQL and document Snowflake validation boundary.
- [x] Add optional durable outbox/spool for Firehose replay, bounded retention and deduplication; use batch delivery with partial failure handling. Preserve primary-ingestion availability and explicitly document at-least-once semantics and failure windows.
- [x] Test duplicate requests, replica loss, restarts, queue pressure, DB outage/recovery, simulated AWS throttling and partial failures.

**Verified progress:** [PR #106](https://github.com/CoreyLeath-code/SentinelAI/pull/106) adds fail-closed PostgreSQL writes, request validation, bounded database pools/timeouts and passing [warehouse outage/recovery CI](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48132549572). [PR #107](https://github.com/CoreyLeath-code/SentinelAI/pull/107) adds stable IDs, migration 002, fingerprint-based duplicate/conflict detection and passing [concurrent retry and restart tests](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48133530827). [PR #108](https://github.com/CoreyLeath-code/SentinelAI/pull/108) adds bounded graceful shutdown, queue memory limits, Go race tests and passing [SIGTERM/restart validation](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48134572736). [PR #109](https://github.com/CoreyLeath-code/SentinelAI/pull/109) adds atomic bounded outbox capture and passing [capacity rollback/restart contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48136294215). [PR #110](https://github.com/CoreyLeath-code/SentinelAI/pull/110) adds the durable leased worker, migration 004, separate database role, retry recovery and passing [PostgreSQL worker contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48138474455). [PR #111](https://github.com/CoreyLeath-code/SentinelAI/pull/111) adds bounded batch delivery, partial failure handling and passing [worker/batch contract and Go race tests](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48140957705). [PR #112](https://github.com/CoreyLeath-code/SentinelAI/pull/112) adds dead-letter quarantine, operator replay and passing [PostgreSQL dead-letter contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48142545237). [PR #113](https://github.com/CoreyLeath-code/SentinelAI/pull/113) adds recovery audit, explicit retention, migration 006 and passing [PostgreSQL retention and pruning contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48143618833). [PR #114](https://github.com/CoreyLeath-code/SentinelAI/pull/114) adds aggregate monitoring and passing [Prometheus rule/worker contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48144872993) and [restricted scrape/outage CI](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48144872640). [PR #115](https://github.com/CoreyLeath-code/SentinelAI/pull/115) passed the [integrated resilience drill](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48145907781): verified job logs confirm 25 unique primary events, 25 matching durable payloads, all 25 simulated deliveries drained, consistent ledger and passing Go race test. **Phase 3 complete at the reference CI gate.** The AWS response and worker lease expiry are simulated; production-scale performance, live AWS/S3 and deployment-specific validation remain separate gates. Durable capture is explicitly opt-in and fails closed on capacity exhaustion; capture disabled keeps primary ingestion independent of mirror capacity.

**Exit:** committed primary events survive tested restart/recovery; retry duplicates are handled; replay behavior is evidenced; Go race tests and full-stack smoke tests pass.

## Phase 4 — P1: Operational monitoring and incident management

- [x] Persist model/version/feature baselines and drift events with window definitions; add deduplicated persisted incidents, acknowledgment, resolution and audit history.
- [ ] Add Prometheus alert rules for availability, errors, latency, drift, warehouse and mirror pressure; test rule firing, notification and recovery using a local sink.
- [ ] Add structured correlation IDs/logs, bounded-cardinality metrics, actionable dashboards and runbooks; keep LLM summaries advisory, redact sensitive data and test fallback/timeouts.
- [ ] Define service indicators, error budgets and escalation/incident workflow; rehearse a failed dependency and restoration.

**Verified progress:** [PR #116](https://github.com/CoreyLeath-code/SentinelAI/pull/116) merged with 11/11 reported workflows, including passing [native HTTP and PostgreSQL versioned drift persistence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48147899029). [PR #117](https://github.com/CoreyLeath-code/SentinelAI/pull/117) merged with 11/11 reported workflows, including passing [incident correlation and restricted dashboard/TLS contracts](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48149383043). [PR #118](https://github.com/CoreyLeath-code/SentinelAI/pull/118) merged with 11/11 reported workflows and passing [operator lifecycle and transactional audit contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48150584530). [PR #119](https://github.com/CoreyLeath-code/SentinelAI/pull/119) merged with 10/10 reported workflows; verified [local Alertmanager delivery CI](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48152401613) recorded 3 requests, one intentional failure, one firing and one resolved notification. [PR #120](https://github.com/CoreyLeath-code/SentinelAI/pull/120) merged with 10/10 reported workflows, including passing [durable incident notification contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48153756414). [PR #121](https://github.com/CoreyLeath-code/SentinelAI/pull/121) merged with 10/10 reported workflows including [notification capacity, recovery and health contracts](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48155599539). [PR #122](https://github.com/CoreyLeath-code/SentinelAI/pull/122) merged with 10/10 reported workflows, including [completed notification retention contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48157003076). [PR #123](https://github.com/CoreyLeath-code/SentinelAI/pull/123) merged with 11/11 reported workflows, including [service monitoring and warehouse recovery](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48160763047) and [Prometheus rule tests](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48160763098). [PR #124](https://github.com/CoreyLeath-code/SentinelAI/pull/124) merged with 10/10 reported workflows, including passing [SLO rule contracts](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48162327789). [PR #125](https://github.com/CoreyLeath-code/SentinelAI/pull/125) merged with 11/11 reported workflows including [structured correlation TLS contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48168103848). [PR #126](https://github.com/CoreyLeath-code/SentinelAI/pull/126) merged with 10/10 reported workflows, including [Grafana provisioning and live query contract](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48169379765). Phase 4 remains open pending end-to-end operational fault acceptance and evidence review.

**Exit:** a synthetic drift event generates a persisted alert, observable notification and acknowledgment; fault drill records diagnosis and recovery.

## Phase 5 — P1: Deployment and recovery

- [ ] Reconcile existing Helm/Kubernetes assets with the reference services; validate renders, readiness/startup/liveness, resource limits, security contexts, network policies and rollout/rollback.
- [ ] Version DB migrations; perform backup/restore drill with test data and record actual recovery time/data loss.
- [ ] Validate Terraform and least-privilege workload identity; create opt-in, budget-bounded live Firehose-to-S3 smoke test with disposable data/prefix, encryption and cleanup. No billable deployment in ordinary CI.
- [ ] Provide environment-specific installation, upgrade, rollback, retention and secrets documentation.

**Exit:** clean staging deployment, smoke tests, rollback and recovery evidence linked. Live cloud and Snowflake remain unverified until separately executed; do not claim those environments are ready without evidence.

## Phase 6 — P1: Performance and quality evidence

- [ ] Benchmark native C++ and end-to-end HTTP/warehouse paths; run reproducible load/soak scenarios and report p50/p95/p99, throughput, errors, CPU/memory and environment.
- [ ] Evaluate drift detection with documented representative labeled data, leakage controls, varied shifts and zero-bin cases; report false positives/negatives and uncertainty. If unavailable, explicitly scope v0.2.0 to synthetic/reference validation.
- [ ] Establish a versioned baseline and regression limits on comparable runners; add contract, integration and failure-path coverage.

**Initial proposed targets (not measured):** 100 events/s sustained for 30 minutes on a documented staging profile, ingestion p95 <= 200 ms, <0.1% unexpected request failures, no accepted primary event loss in the defined restart test, >=80% line coverage for changed critical modules. Revise targets based on measured baseline and record reasons; no uptime claim without observation over the stated window.

**Exit:** raw results, scripts, commit SHA, runtime/hardware and explicit limitations published; targets met or release scope adjusted transparently.

## Phase 7 — P0 release gate: v0.2.0

- [ ] Reconcile changelog with actual v0.1.1 release and add v0.2.0 notes covering compatibility, security, upgrades and limitations.
- [ ] Fix tag-specific release notes lookup; validate tagged source and changelog, all required CI/security/integration gates and main ancestry.
- [ ] Build all reference application images (ingestion, drift, LLM guard, dashboard); scan them, publish versioned GHCR tags and record immutable digests, SBOMs, provenance and source archive SHA-256. Do not advance latest before candidate validation.
- [ ] Verify assets and checksums, pull images by digest, smoke-test the exact released stack, document prior known-good deployment and rollback.
- [ ] Publish release only after the scoped exit criteria are verified. Record commit, PRs, workflow links, artifacts, digests, performance evidence and unresolved limitations; mark roadmap items complete only with evidence.

### Promotion policy

One focused PR per work package; require relevant checks and review before merging. Keep the README checklist linked to this document. No automatic claim of 100% production readiness from CI alone. A production deployment additionally needs environment-specific security, capacity, recovery, privacy and operational sign-off.

### Release procedure (maintainer, after gates)

From a clean checkout of verified main, review the v0.2.0 changelog and release workflow, then create and push an annotated v0.2.0 tag. The existing tag-triggered workflow must be updated and verified first. Inspect GitHub Releases, Actions and GHCR for successful publication and record the digest-based smoke test. Do not overwrite an existing release tag if publication fails; fix and use the documented recovery policy.
