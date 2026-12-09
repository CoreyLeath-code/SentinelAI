# Service coverage gates

The Go ingestion unit job runs the existing unit suite with the race detector and atomic statement instrumentation. It publishes a function report, raw coverprofile and per-file weighted statement counts. The authentication module must reach at least 80% statement coverage. The whole Go package is measured but is not yet subject to an aggregate threshold: opt-in integration tests are not run in this job, so outbox persistence and process startup may be underrepresented. Existing PostgreSQL and resilience integration jobs remain unchanged.

The drift persistence job runs the stateless native/HTTP test suite and existing real PostgreSQL persistence contract with coverage.py, accumulating coverage only for drift-engine/server.py. It requires at least 80% executable Python line coverage, with JSON evidence and missing-line reporting. The separate sanitizer job remains intact.

Go statement coverage is not line coverage. These scoped gates do not imply that every critical module meets the broader roadmap target. Review the actual measured output and prioritize uncovered failure paths before extending or declaring the aggregate target satisfied. No coverage percentages are claimed prior to the first successful run.


## Verified service baseline

[PR #148](https://github.com/CoreyLeath-code/SentinelAI/pull/148) merged with nine passing workflows, 21 integration jobs and five benchmark jobs. [Go unit evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48201715511/job/147955436779) records 273/718 covered statements (38.02%) and auth.go 26/26 (100%). Outbox worker was 5/92, dead-letter 0/53, batch 27/76, and main.go 100/297. The [Python drift API evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48201715511/job/147955436948) records 220/234 executable lines (94.02%). These scoped results are not an aggregate 80% Go acceptance claim.

## Combined unit and PostgreSQL coverage

The integrated resilience job first runs the existing HTTP replica/database outage drill and simulated Firehose delivery contract unchanged. After the queue has drained, it stops the gateway and ingestion replicas and runs the Go suite under the race detector and atomic statement coverage with disposable owner, worker and operator database roles. The standalone suite explicitly disables the HTTP-originated resilience test to avoid repeating its one-time fixture, and requires positive PASS records for worker, batch, dead-letter and retention PostgreSQL contracts. These exercise actual database transactions and permissions with simulated external delivery, not live AWS.

The raw profile, function report, test log and per-file summary are retained separately from the unit baseline. The existing 80% authentication gate remains enforced; no aggregate 80% claim is made before measured combined results. The coverage report does not instrument the separate HTTP service processes or the earlier resilience test. Additional fail-closed tests cover invalid operator identities, missing worker configuration and a canceled worker loop. The remaining gap will guide subsequent test development.
