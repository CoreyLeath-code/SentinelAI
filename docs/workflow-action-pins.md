# GitHub Actions pin evidence — Phase 2

Replace mutable refs only with the exact commits already observed in successful CI or previously pinned in the repository. This is not an action version upgrade or a new third-party code audit. Keep workflow permissions, triggers, test commands and security enforcement unchanged.

| Original action ref | Commit | Evidence |
|---|---|---|
| actions/checkout@v4 | `11d5960a326750d5838078e36cf38b85af677262` | [Quality](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48314496951) |
| actions/checkout@v7 | `3d3c42e5aac5ba805825da76410c181273ba90b1` | [Dependency review](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48314497012) |
| actions/setup-python@v5 | `a26af69be951a213d495a4c3e4e4022e16d87065` | [Quality](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48314496951) |
| actions/setup-go@v5 | `40f1582b2485089dde7abd97c1529aa768e1baff` | Existing pin in data-validation.yml and ci-cd.yml |
| actions/upload-artifact@v4 | `ea165f8d65b6e75b540449e92b4886f43607fa02` | [Benchmarks](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48314496984) |
| actions/dependency-review-action@v4 | `2031cfc080254a8a887f58cffee85186f0e49e48` | [Dependency review](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48314497012) |
| trufflesecurity/trufflehog@v3.95.2 | `17456f8c7d042d8c82c9a8ca9e937231f9f42e26` | [Security Analysis](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48314497100) |
| github/codeql-action/init and analyze @v3 | `bd1677e6543e453c6fa94c1e3b3227af5a7d69d6` | [CodeQL](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48314496890) |

Existing exact pins in container-security.yml and data-validation.yml remain unchanged. The release workflow's local reusable workflow reference is also unchanged.

Remaining mutable refs identified in the inspected workflow files: actions/setup-node@v4, hashicorp/setup-terraform@v3, softprops/action-gh-release@v2, docker/login-action@v3, docker/metadata-action@v5, docker/build-push-action@v6. Resolve and verify their exact upstream revisions in a later patch; do not claim full repository pin coverage yet. The release workflow runs candidate checks on relevant PRs, but publication jobs are skipped; actual publication behavior still needs tag-specific release validation.

Fresh CI must confirm the new pins. Maintain them through reviewed updates rather than permanently freezing vulnerable action versions. Pinning top-level actions does not establish immutable transitive dependencies, runner images, or container base layers.

## PR #155 verification and remaining pins

[PR #155](https://github.com/CoreyLeath-code/SentinelAI/pull/155) merged after all thirteen reported workflows passed and Codex reported no findings. CodeRabbit was rate-limited. Release candidate checks passed in non-publishing mode; publication jobs were skipped and PR scans are reporting-only.

| Original ref | Exact commit | Provenance |
|---|---|---|
| actions/setup-node@v4 | `49933ea5288caeca8642d1e84afbd3f7d6820020` | [Frontend security job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48316003046/job/148345437849) |
| hashicorp/setup-terraform@v3 | `b9cd54a3c349d3f38e8881555d616ced269862dd` | [Terraform validation job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48316003238/job/148345438839) |
| softprops/action-gh-release@v2 | `3bb12739c298aeb8a4eeaf626c5b8d85266b0e65` | [Upstream commit](https://github.com/softprops/action-gh-release/commit/3bb12739c298aeb8a4eeaf626c5b8d85266b0e65) |
| docker/login-action@v3 | `c94ce9fb468520275223c153574b00df6fe4bcc9` | [Upstream commit](https://github.com/docker/login-action/commit/c94ce9fb468520275223c153574b00df6fe4bcc9) |
| docker/metadata-action@v5 | `c299e40c65443455700f0fdfc63efafe5b349051` | [Upstream commit](https://github.com/docker/metadata-action/commit/c299e40c65443455700f0fdfc63efafe5b349051) |
| docker/build-push-action@v6 | `10e90e3645eae34f1e60eeb005ba3a3d33f178e8` | [Upstream commit](https://github.com/docker/build-push-action/commit/10e90e3645eae34f1e60eeb005ba3a3d33f178e8) |

The four publishing action SHAs were resolved from the upstream major-version refs on 2026-12-09, not from executed release jobs. This is provenance, not an independent source audit. A YAML-based regression gate now checks job-level reusable workflow and step-level action references in all top-level workflow YAML files. Local references use the checked-out revision; remote references must use a full commit SHA (or image digest for Docker actions). Tests cover mutable tags, abbreviated SHAs, reusable workflows, quoted YAML and local actions. The gate does not recursively inspect composite actions or the transitive behavior of remote actions. Weekly Dependabot GitHub Actions updates already exist. Fresh CI acceptance remains pending.

## Verified pin regression gate

[PR #156](https://github.com/CoreyLeath-code/SentinelAI/pull/156) merged with twelve successful workflows, 21 integration jobs and five benchmark jobs. [Quality gate](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48318152537/job/148353086945) passed all five action-pin tests and verified thirteen workflow files. The initial HTTP baseline p95 was 121.88 ms; the [rerun](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48318152672/job/148355457063) passed at 4.24 ms with unchanged thresholds. Cause of the initial spike remains unconfirmed. Codex reviewed the pre-fixture-fix revision; CodeRabbit was rate-limited. Publication jobs and transitive action dependencies remain outside this gate.
