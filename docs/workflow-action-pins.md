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

Remaining mutable refs identified in the inspected workflow files: actions/setup-node@v4, hashicorp/setup-terraform@v3, softprops/action-gh-release@v2, docker/login-action@v3, docker/metadata-action@v5, docker/build-push-action@v6. Resolve and verify their exact upstream revisions in a later patch; do not claim full repository pin coverage yet. The release workflow is not executed by normal PR CI, so its behavior still needs release-candidate validation.

Fresh CI must confirm the new pins. Maintain them through reviewed updates rather than permanently freezing vulnerable action versions. Pinning top-level actions does not establish immutable transitive dependencies, runner images, or container base layers.
