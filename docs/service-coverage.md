# Service coverage gates

The Go ingestion unit job runs the existing unit suite with the race detector and atomic statement instrumentation. It publishes a function report, raw coverprofile and per-file weighted statement counts. The authentication module must reach at least 80% statement coverage. The whole Go package is measured but is not yet subject to an aggregate threshold: opt-in integration tests are not run in this job, so outbox persistence and process startup may be underrepresented. Existing PostgreSQL and resilience integration jobs remain unchanged.

The drift persistence job runs the stateless native/HTTP test suite and existing real PostgreSQL persistence contract with coverage.py, accumulating coverage only for drift-engine/server.py. It requires at least 80% executable Python line coverage, with JSON evidence and missing-line reporting. The separate sanitizer job remains intact.

Go statement coverage is not line coverage. These scoped gates do not imply that every critical module meets the broader roadmap target. Review the actual measured output and prioritize uncovered failure paths before extending or declaring the aggregate target satisfied. No coverage percentages are claimed prior to the first successful run.
