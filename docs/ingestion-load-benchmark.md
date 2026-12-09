# Phase 6: authenticated ingestion load benchmark

This is an isolated reference benchmark, not a production load test. The Performance Benchmarking workflow starts a disposable Docker Compose warehouse, three Go ingestion replicas with the dedicated database role, and the NGINX gateway. Firehose and durable outbox capture are disabled. The Python client is restricted to loopback port 8080 and requires explicit disposable-stack approval. Never run it against an existing production database or a port forwarded to another environment.

The CI test sends synthetic uniquely identified requests with a configured bearer token:
- Baseline: 200 requests in batches of four with a 40 requests/s offered-rate ceiling.
- Stress: 1,200 requests with up to 32 concurrent clients, no pacing.
- Recovery: after a three-second cooldown, 80 requests with the baseline pacing.
- A pre-load unauthenticated request must return 401.
- Acknowledged HTTP 202 responses must contain the exact submitted event ID. Retry one accepted event with the same payload and require the same acknowledgment.
- Stress may return HTTP 429 under the gateway's configured rate limit. Record whether throttling was actually observed. A run without observed throttling does not prove the rate-limit rejection path.
- Baseline and recovery must accept all requests. Unexpected responses, malformed acknowledgments, missing accepted rows, unacknowledged persisted rows or duplicate rows fail the contract.

The harness records actual attempted and accepted requests/s, p50/p95/p99 successful latency, response status distribution, reconciliation counts, environment and commit. It includes HTTP connection setup and excludes queue wait before a worker starts. The paced scenario is bounded and does not attempt to catch up when slow. The workflow collects a post-run Docker resource snapshot (not peak load CPU/RSS). It uploads the measured JSON and snapshot, then destroys the disposable stack. These are short closed-loop/limited paced tests; the separate controlled-arrival-rate full soak and continuous resource measurements are documented below. The 100 events/s for 30 minutes, p95 <= 200 ms and <0.1% errors targets passed in the isolated reference run, not a production capacity test.

## Verified native CLI baseline

[PR #141](https://github.com/CoreyLeath-code/SentinelAI/pull/141), [CI job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48193847732/job/147928337766), tested merge SHA `bd46f895ceca576f26c4639f0f241a2ef9355286`; Linux x86_64, four logical CPUs, Python 3.11.18, optimized C++ CLI; 200 attempts per scenario, zero errors across 1,200 attempts.

| Bins | Concurrency | Successful ops/s | p50 ms | p95 ms | p99 ms |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 1 | 659.76 | 1.46 | 1.61 | 1.73 |
| 32 | 4 | 1338.30 | 2.86 | 4.27 | 4.90 |
| 32 | 16 | 1263.27 | 11.28 | 19.36 | 22.28 |
| 4096 | 1 | 381.83 | 2.67 | 2.92 | 3.26 |
| 4096 | 4 | 836.14 | 4.73 | 6.11 | 7.61 |
| 4096 | 16 | 876.02 | 16.89 | 28.61 | 31.04 |

These measured values include process launch, serialization and validation. They are not HTTP or production throughput. The hosted-runner results are a reference measurement, not a strict performance threshold. Raw evidence: [CI artifact](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48193847732/artifacts/16234115118).


## Verified HTTP baseline and overload evidence

[PR #142](https://github.com/CoreyLeath-code/SentinelAI/pull/142) merged with 9/9 workflows and 19/19 integration jobs. [Measured HTTP job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48195703045/job/147934788752), tested merge SHA `6f84620e716c9b28f0c34fa6ee7aa6dc46d0bcfb`, four logical CPUs, Linux x86_64, Python 3.11.18.

| Scenario | Attempts | Accepted | HTTP 429 | Accepted/s | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 200 | 200 | 0 | 39.97 | 1.66 | 3.66 | 14.90 |
| Stress | 1200 | 247 | 953 | 533.06 | 13.52 | 81.65 | 110.84 |
| Recovery | 80 | 80 | 0 | 39.97 | 1.74 | 2.24 | 2.37 |

All 527 unique acknowledged events were persisted exactly once; no missing, unexpected or duplicate rows. Authentication denial returned 401 and identical retry returned 202. Stress throughput is a sub-second burst, not sustainable capacity. The observed 429s are expected gateway throttling.

## Sustained ingestion soak

The Performance Benchmarking workflow runs a 15-second short contract at 40 scheduled arrivals/s on PR and main builds. To run the full 1,800-second soak, open Actions > Performance Benchmarking > Run workflow and enable the boolean full_soak input. The full run schedules 100 arrivals/s (180,000 total), matching the current gateway rate limit. No gateway setting is loosened. Both modes build a fresh local Compose stack with three ingestion replicas and least-privilege PostgreSQL credentials; Firehose and outbox capture are disabled.

The driver uses monotonic scheduled arrival slots, caps in-flight work at 32 requests, counts missed slots, and does not queue catch-up bursts. It reports attempted response codes, accepted latency percentiles, actual successful throughput and exact persisted event reconciliation. The resource monitor samples all five live containers every five seconds, records CPU percentage and memory bytes in JSONL, and summarizes sampled peaks and first/last memory. Container identity and restart counts must remain unchanged. Docker samples are observations, not exact instantaneous maxima or proof of absence of memory leaks. Samples with incomplete container coverage, missing monitoring or gaps over 15 seconds fail acceptance.

Full acceptance requires the full duration, under 0.1% unsuccessful scheduled arrivals (including throttling and skipped slots), accepted p95 at most 200 ms, zero missing/extra/duplicate rows, and no observed container restarts or monitoring failures. Actual accepted throughput is reported; the 100/s offered target is not a guarantee of 100 successful/s. The short contract exercises the harness without claiming full-duration acceptance. The raw JSON summary and resource samples are uploaded before isolated volume cleanup. Run evidence must be inspected before marking the roadmap complete.


## Verified short soak

[PR #143](https://github.com/CoreyLeath-code/SentinelAI/pull/143) merged with 9/9 workflows, 19/19 integration jobs and 4/4 benchmark jobs. The [short soak job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48196822994/job/147938681949), tested merge SHA `da6ff91338094098d910b0bfff3ea6c62f730a6f`, measured 600/600 accepted and persisted events over 15.0003 seconds (39.9993 accepted/s), no missed arrivals, p50 2.05 ms, p95 2.32 ms, p99 3.00 ms, no unexpected or duplicate rows, unchanged restart counts and three complete resource samples with maximum gap 5.00 seconds. Peak sampled memory: PostgreSQL 35.56 MiB, highest ingestion replica 6.53 MiB, NGINX 5.59 MiB. These are short-duration observations, not full soak evidence or proof of absence of leaks.

## Versioned regression budgets

See [baseline v1](../benchmarks/performance_baseline_v1.json) and the associated [gate](../benchmarks/check_performance.py). The reference profile is Linux x86_64 with four logical CPUs and Python 3.11. A changed profile fails explicitly rather than silently comparing unlike workloads. Hardware models, hosted runner contention, compiler and OS image changes can still affect results within this profile; it is not a controlled hardware equivalence claim.

The six native scenario throughput floors are 40% of measured reference throughput and p95 ceilings are four times the measured values. The paced HTTP floor is 35 accepted/s, with p95 at most 50 ms; stress p95 at most 200 ms. Short soak requires at least 39 accepted/s, p95 at most 50 ms and at most 1% unsuccessful scheduled arrivals. These intentionally broad provisional limits catch gross regressions without treating a single hosted-runner observation as a statistical distribution. Refine only with multiple comparable runs and documented review. No stress throughput floor is imposed because rate-limited bursts depend on gateway timing.

Full soak retains the under-0.1% failure requirement and p95 at most 200 ms, and adds a provisional floor of 99.8 accepted/s including drain. Persistence, restart, monitoring and accounting checks are mandatory. This is a tolerance around the 100/s scheduled target, not evidence of measured sustained capacity. The full reference soak passed in PR #153 as documented below. Run future full tests explicitly from Actions and retain artifacts. The CI gate does not weaken existing workload assertions; live deployment and production capacity remain separate acceptance gates.

## Short soak rerun and explicit full validation

[PR #152](https://github.com/CoreyLeath-code/SentinelAI/pull/152) initially exceeded the unchanged 50 ms short-soak p95 budget (117.31 ms; 600/600 persisted). The [rerun](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48249929832/job/148119352312) passed: 600/600 accepted and persisted, 39.9993 accepted/s, p50 2.28 ms, p95 2.56 ms, p99 3.62 ms, no missed arrivals or monitoring errors. The initial spike's root cause remains unconfirmed; both observations are retained.

For PR #153 only, the exact same-repository PR head branch `validation/full-soak-phase6` explicitly selected the existing full-duration test. This one-time trigger is removed following verification; future full tests use explicit workflow dispatch. Ordinary PRs, forks and main pushes retain short mode. This bounded reference CI validation uses no live AWS, production credentials or production data. All existing 1,800-second, throughput, latency, persistence, failure and resource budgets are unchanged. Do not mark the full soak complete until its actual CI evidence is reviewed.

## Verified full-duration reference soak

[PR #153](https://github.com/CoreyLeath-code/SentinelAI/pull/153) merged with nine successful workflows, 21 integration jobs and five benchmark jobs. The [full soak job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48251012282/job/148121118332) reported `FULL_SOAK: true`, mode full and a passing v1 regression gate, with tested merge SHA `4826abbb1c9b283682661b8c26a4214af7cab582`. [Raw summary and resource sample artifact](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48251012282/artifacts/16260018193) was uploaded (30-day retention); the numbers below are transcribed from the job log, not an independent analysis of the ZIP.

| Metric | Measured |
|---|---:|
| Scheduled duration | 1,800 s |
| Elapsed including drain | 1,800.000727619 s |
| Scheduled / accepted / persisted | 180,000 / 180,000 / 180,000 |
| Accepted throughput | 99.9999596 events/s |
| Missed arrivals / failures | 0 / 0 |
| p50 / p95 / p99 | 0.983 / 1.091 / 1.751 ms |
| Missing / unexpected / duplicate rows | 0 / 0 / 0 |
| Restart counts and container identities | Unchanged |
| Complete resource samples / max gap | 360 / 5.010 s |
| Monitor errors | 0 |

Linux x86_64 (kernel 7.0.0-1020-azure, glibc 2.43), four logical CPUs, Python 3.11.18; three Go replicas, NGINX and PostgreSQL. Peak sampled CPU and memory from the job summary:

| Container | CPU % | Memory bytes |
|---|---:|---:|
| Ingestion 1 | 3.47 | 9,974,055 |
| Ingestion 2 | 3.19 | 10,256,122 |
| Ingestion 3 | 3.28 | 10,096,738 |
| NGINX | 3.40 | 6,082,789 |
| PostgreSQL | 10.50 | 122,683,392 |

This satisfies the defined full-duration reference performance gate; no live AWS, Snowflake, TLS deployment or production capacity claim follows. Memory includes cache and workload growth; the observed sample trajectory is not proof of no leaks. Keep the v1 provisional budgets unchanged: comparable-profile short runs include both the earlier 117.31 ms failure and the 2.56 ms passing rerun; one full run does not establish statistical stability across hosts. Future baseline tightening requires additional comparable observations. Retain this summary even after CI artifacts expire.
