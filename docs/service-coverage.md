# Service coverage gates

The Go ingestion unit job runs the existing unit suite with the race detector and atomic statement instrumentation. It publishes a function report, raw coverprofile and per-file weighted statement counts. The authentication module must reach at least 80% statement coverage. The whole Go package is measured but is not yet subject to an aggregate threshold: opt-in integration tests are not run in this job, so outbox persistence and process startup may be underrepresented. Existing PostgreSQL and resilience integration jobs remain unchanged.

The drift persistence job runs the stateless native/HTTP test suite and existing real PostgreSQL persistence contract with coverage.py, accumulating coverage only for drift-engine/server.py. It requires at least 80% executable Python line coverage, with JSON evidence and missing-line reporting. The separate sanitizer job remains intact.

Go statement coverage is not line coverage. These scoped gates do not imply that every critical module meets the broader roadmap target. Review the actual measured output and prioritize uncovered failure paths before extending or declaring the aggregate target satisfied. No coverage percentages are claimed prior to the first successful run.


## Verified service baseline

[PR #148](https://github.com/CoreyLeath-code/SentinelAI/pull/148) merged with nine passing workflows, 21 integration jobs and five benchmark jobs. [Go unit evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48201715511/job/147955436779) records 273/718 covered statements (38.02%) and auth.go 26/26 (100%). Outbox worker was 5/92, dead-letter 0/53, batch 27/76, and main.go 100/297. The [Python drift API evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48201715511/job/147955436948) records 220/234 executable lines (94.02%). These scoped results are not an aggregate 80% Go acceptance claim.

## Combined unit and PostgreSQL coverage

The integrated resilience job first runs the existing HTTP replica/database outage drill and simulated Firehose delivery contract unchanged. After the queue has drained, it stops the gateway and ingestion replicas and runs the Go suite under the race detector and atomic statement coverage with disposable owner, worker and operator database roles. The standalone suite explicitly disables the HTTP-originated resilience test to avoid repeating its one-time fixture, and requires positive PASS records for worker, batch, dead-letter and retention PostgreSQL contracts. These exercise actual database transactions and permissions with simulated external delivery, not live AWS.

The raw profile, function report, test log and per-file summary are retained separately from the unit baseline. The existing 80% authentication gate remains enforced; no aggregate 80% claim is made before measured combined results. The coverage report does not instrument the separate HTTP service processes or the earlier resilience test. Additional fail-closed tests cover invalid operator identities, missing worker configuration and a canceled worker loop. The remaining gap will guide subsequent test development.


## Verified combined Go coverage

[PR #149](https://github.com/CoreyLeath-code/SentinelAI/pull/149) merged with ten passing workflows, 21 integration jobs and five benchmark jobs. [Combined coverage evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48202932222/job/147959572933), tested merge SHA `729b23a5a2711e3f56df7265eb3b30e95c1519af`, records 385/718 statements (53.62%), compared with the prior unit-only 273/718 (38.02%). Batch processing reached 67/76 (88.16%), worker 51/92 (55.43%), and dead-letter 26/53 (49.06%). Authentication stayed at 26/26. These are statement coverage measurements, not line coverage.

## In-process ingestion transaction coverage

The new opt-in PostgreSQL contract runs only against the explicitly isolated fixture after the HTTP resilience drill has drained the queue. It calls the real HTTP mux from the instrumented test binary, verifies the restricted ingestion role, tests primary-only and transactional outbox writes, identical and conflicting retries, generated identities, readiness and draining, a deliberately exhausted capacity ledger with transactional rollback, successful worker settlement and failed readiness/writes with a closed database pool. It verifies actual persisted counts and ledger consistency, and uses the ingestion role to read the aggregate outbox snapshot. The synthetic capacity test is not a 10,000-event workload. The workflow requires the test to pass rather than skip. No production data or AWS delivery is involved. Coverage remains pending CI; aggregate Go coverage is still below the proposed target.


## Verified ingestion transaction coverage

[PR #150](https://github.com/CoreyLeath-code/SentinelAI/pull/150) merged with ten successful workflows, 21 integration jobs and five benchmark jobs. [Combined coverage evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48204200288/job/147963836545) records 464/718 statements (64.62%), main.go 161/297 (54.21%), outbox capture 16/19 (84.21%) and outbox metrics 36/45 (80%). The logHandler function reached 80.7%; the main entry point and serveUntilShutdown were uninstrumented. This is not full-service 80% coverage.

## Lifecycle contracts and regression guard

New tests exercise shutdown with a fake mirror, listener bind failure, response logging, missing operator records, stale/missing leases, canceled worker startup and polling cancellation using the disposable PostgreSQL fixture. No live AWS calls are required. The integration job must positively report the lifecycle contract passing. Its combined profile is subject to a 64.6% aggregate floor and individual file floors rounded down from PR #150 (100% auth, 76% Firehose, 54% main, 84% outbox, 88% batch, 49% dead-letter, 80% metrics, 55% worker, 66% logging). This provisional floor prevents material regression; it is not a replacement for the broader 80% target. The isolated unit profile retains its existing independent authentication gate. Actual new measurements remain pending.

## Verified lifecycle coverage

[PR #151](https://github.com/CoreyLeath-code/SentinelAI/pull/151) merged with ten successful workflows and 21 integration jobs. The [combined coverage job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48205499924/job/147968255689) reported 530/718 statements (73.82%) in the JSON summary and 73.7% in the Go function report; retain both reports rather than treating them as identical. The JSON summary reports main.go 177/297 (59.60%), outbox dead-letter 45/53 (84.91%), outbox metrics 44/45 (97.78%), worker 68/92 (73.91%) and request logging 27/33 (81.82%). The function report records serveUntilShutdown at 84.2% and main at 0%. All integration regression checks passed.

## Startup and command dispatch contracts

The process entry point delegates to a serial lifecycle function that returns sanitized errors and completes deferred cleanup before the outer process exits. Unit tests cover missing or malformed configuration and operator command rejection. The opt-in PostgreSQL fixture exercises warehouse startup, shutdown, repeat metric registration and invalid Firehose configuration with no live AWS traffic. CI requires a positive PASS for the startup fixture. The 73% aggregate regression floor is conservatively below both PR #151 reports; existing per-file floors are retained. New coverage is pending CI; the 80% target and full-duration soak remain open.

## Verified startup coverage and aggregate target

[PR #152](https://github.com/CoreyLeath-code/SentinelAI/pull/152) merged with ten successful workflows and 21 integration jobs. The [combined coverage report](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48249929810/job/148117519471) records 603/728 statements (82.83%), consistent with the Go function report (82.8%). main.go reached 250/307 (81.43%) and runIngestion 78.5%. The aggregate 80% Go statement target has been met on the disposable reference fixture; it does not imply 80% coverage of every file or branch. The proposed aggregate CI floor is now 80%, without relaxing the existing per-file and independent authentication gates.

## Verified enforced coverage gate

[PR #153](https://github.com/CoreyLeath-code/SentinelAI/pull/153) merged after nine successful workflows and 21 integration jobs. The [coverage gate](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48251012449/job/148121119778) tested merge SHA `4826abbb1c9b283682661b8c26a4214af7cab582` and reported 603/728 statements (82.83%), authentication gate true, and no integration gate failures with the enforced 80% aggregate floor. The measured Go coverage is statement coverage; native C++ and Python drift API use line coverage. This is a scoped reference acceptance, not uniform 80% coverage of every critical file, branch or service. Firehose and worker files remain below 80%; the existing individual regression floors remain enforced. Broader per-module and deployment-specific coverage remain follow-up work.
