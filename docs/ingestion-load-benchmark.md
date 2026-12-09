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
