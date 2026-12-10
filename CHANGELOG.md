# Changelog

All notable release-level changes to SentinelAI are documented here.

## [Unreleased]

## [0.2.0] - planned; not published

### Added

- Version 2 drift contract with normalized histograms, deterministic zero-bin handling, strict native and HTTP validation, bounded execution, and parity/sanitizer tests.
- Durable PostgreSQL ingestion with stable event identities, idempotent retries, versioned migration ledger and optional durable Firehose outbox, dead-letter recovery and retention.
- Persisted drift/incident lifecycle, operator audit, durable notifications, Prometheus/Grafana monitoring, SLO rules and recovery contracts.
- Opt-in reference TLS and segmented network profiles, restricted database identities, verified backend TLS, dashboard client-certificate authorization and supply-chain inventories.
- Helm staging and rollback contracts, logical backup/restore rehearsals, mocked Terraform security validation and opt-in disposable AWS delivery/cleanup tooling.
- Native and end-to-end benchmark contracts, synthetic quality evaluation, reference soak and coverage gates; exact four-image release candidate and digest-smoke tooling.

### Changed

- Drift contract v2 is intentionally incompatible with some v0.1.x inputs and statistical decisions; consult the migration and compatibility guides before upgrading.
- Protected application routes require explicit service credentials; private metrics, TLS and database-role configuration require environment-specific provisioning.
- New warehouse schemas require migration-ledger checks; application rollback does not reverse database changes.
- Versioned container promotion is gated on verified artifacts and enforcing security checks; moving release aliases are not advanced by the candidate workflow.

### Known limitations and release blockers

- This is a planned reference release, not a published release or a production certification. All four reference application images passed enforcing HIGH/CRITICAL scans in PR #188; final exact-source scans and publication gates remain open. Live AWS/EKS and Snowflake certification are deferred outside the reference-release scope; deployment-specific review remains mandatory; see [roadmap](PRODUCTION_ROADMAP.md) and [candidate notes](RELEASE_NOTES_v0.2.0.md).

## [0.1.1] - 2026-11-11

The [v0.1.0...v0.1.1 source comparison](https://github.com/CoreyLeath-code/SentinelAI/compare/v0.1.0...v0.1.1) verifies 25 intervening commits. The tag resolves to [283f228](https://github.com/CoreyLeath-code/SentinelAI/commit/283f228b563c6a721c1bd348291b46fd0cd344e9). The [GitHub Release](https://github.com/CoreyLeath-code/SentinelAI/releases/tag/v0.1.1) was published on 2026-11-11 at 18:23:31 UTC and the release API lists no uploaded assets. This does not establish historical GHCR digests or rollback suitability.

- Added optional Firehose telemetry mirroring and private S3 delivery configuration, with Go producer tests and AWS telemetry CI.
- Added valid Terraform source, variables and outputs for the optional AWS path; updated example environment and Compose configuration.
- Documented reference evidence boundaries, repository ownership and delivery lifecycle.
- The optional mirror was best-effort, not a transactional dual-write or a verified live production service.

## [0.1.0] - 2026-08-21

### Added

- Reproducible PSI/KS drift-decision benchmark artifacts and documented evidence boundaries.
- Python API test coverage and CI evidence artifacts.
- Go ingestion-service tests plus multi-replica NGINX readiness/load-balancer smoke testing.
- Security workflows covering CodeQL, SAST, dependency review, and supply-chain checks.
- A validated semantic-tag release workflow that creates a GitHub Release and publishes the Go ingestion service to GHCR.

### Changed

- Release automation now requires an explicit semantic-version tag instead of creating tags on every push to `main`.
- Release claims are scoped to implemented statistical drift monitoring, reproducible synthetic benchmarks, and repository-verified service behavior; no production model-quality or fleet-scale performance claim is introduced.

## 2026-08-05

### Recent Code Improvements

| File | Issue | Fix |
|------|-------|-----|
| `api/core/model.py` *(new)* | `core.model` module was missing, crashing on import | Created `SentinelModel` (two-layer MLP) as a proper PyTorch module |
| `api/__init__.py` *(new)* | Package not importable as `api.*` | Added package init file |
| `api/inference.py` | `from core.model import …` caused `ModuleNotFoundError` | Updated to `from api.core.model import SentinelModel` |
| `api/main.py` | `from core.inference import …` caused `ModuleNotFoundError`; missing `GET /` route | Updated import to `from api.inference import run_inference`; added root route |
| `api/auth.py` | Hardcoded `admin/admin` credentials | Reads `API_USERNAME` / `API_PASSWORD` from environment; rejects auth when `API_PASSWORD` is unset |
| `api/routes/inference.py` | Model loaded at import time (blocks startup, crashes without GPU/HuggingFace access); `device_map="auto"` forced CUDA | Lazy-loads model on first request; model name configurable via `LLM_MODEL_NAME` env var; CPU fallback added |
| `backend/app/main.py` | `.cuda()` called unconditionally (crashes on CPU-only hosts); MLflow `start_run()` ran at module level (import fails if MLflow unreachable) | Added `cpu/cuda` device selection; wrapped MLflow block in `try/except` |
| `llm-guard/app.py` | `except Exception: pass` silently swallowed DB errors | Replaced with `logger.exception(…)` + `conn.rollback()` |
| `tests/conftest.py` | `from app.main import app` — wrong package path, caused all tests to fail | Fixed to `from api.main import app` |
| `requirements.txt` | Missing `httpx` (required by FastAPI `TestClient`) and `pydantic` | Added both packages |
