# Integrated ingestion resilience drill

The dedicated CI job exercises the Compose reference deployment with three ingestion replicas, NGINX, PostgreSQL, restricted ingestion and delivery roles, and durable outbox capture. It runs on an isolated disposable runner. Never run the failure-injection script against a deployed or shared Compose project: it deliberately kills a container, stops PostgreSQL and the CI cleanup removes volumes.

## Acceptance contract

1. Submit twelve events with explicit stable IDs through the authenticated HTTP gateway.
2. Abruptly kill one ingestion container, disabling its automatic restart for this drill. Verify two replicas remain, retry the original IDs and submit twelve more unique events. Require conflict rejection for a changed payload.
3. Stop PostgreSQL, require a non-acceptance response, restart it, verify that the rejected event was absent and retry the same ID. Retry the prior accepted events again.
4. Compare the exact expected 25 IDs with both primary rows and outbox rows, confirm payload identity and ledger consistency.
5. Claim all persisted records using the actual database-backed worker. Simulate an expired lease and verify stale acknowledgment cannot remove a record.
6. Use the real batch adapter with a deterministic fake Firehose API: inject a request-level failure representing throttling, then a mixed response with 13 failed members, then successful retry after real backoff delays. Require exact simulated accepted IDs, 25 preserved primary rows, zero queued records and a consistent ledger.

The job runs the Go contract with the race detector and verifies the named test actually passed. It deliberately does not contact AWS, measure throughput or establish an exactly-once downstream guarantee. The lease expiration is accelerated using SQL on disposable test data rather than waiting for or killing a real worker process. The fake request-level failure does not exercise AWS SDK network retry behavior. The test is sequential across fault scenarios, not a sustained load test or a live cloud failover exercise.

Durable capture intentionally rejects new writes when the outbox is full, whereas capture disabled leaves primary ingestion independent of mirror capacity. This is an explicit availability/durability tradeoff; deployment owners must choose and validate the desired mode. Phase 3 acceptance is scoped to reference CI, subject to fresh evidence. Live AWS/S3, production load and deployment-specific recovery remain later gates.
