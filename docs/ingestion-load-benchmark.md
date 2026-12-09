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

The harness records actual attempted and accepted requests/s, p50/p95/p99 successful latency, response status distribution, reconciliation counts, environment and commit. It includes HTTP connection setup and excludes queue wait before a worker starts. The paced scenario is bounded and does not attempt to catch up when slow. The workflow collects a post-run Docker resource snapshot (not peak load CPU/RSS). It uploads the measured JSON and snapshot, then destroys the disposable stack. These are short closed-loop/limited paced tests; a controlled arrival-rate soak and continuous resource measurements remain open. The proposed 100 events/s for 30 minutes, p95 <= 200 ms and <0.1% errors are not yet acceptance claims.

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
