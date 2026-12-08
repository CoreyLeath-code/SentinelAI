# Reference service-level objectives and error budgets

These are proposed engineering objectives, not measured production reliability or contractual SLAs. Evaluate each configured job separately (ingestion-service, drift-engine and llm-guard). The rolling objective window is 30 days.

| Objective | Good events | Eligible events | Target |
|---|---|---|---|
| Request availability | Completed HTTP 2xx | Completed HTTP 2xx or 5xx | 99.9% |
| Operation latency | Observed duration at or below threshold | All observed operation durations | 95% |

Latency thresholds: ingestion 0.5s, drift 2s, LLM guard 10s. The latency SLI uses the actual cumulative histogram bucket count, not a percentile approximation. It includes rejected requests and is independent of availability; a fast error may satisfy latency but not availability. The availability SLI excludes 4xx and 3xx, including authorization and validation errors. It does not measure unreachable requests, gateway errors not observed by the backend, or LLM fallback quality. Counters are aggregated across scraped instances by job after calculating increases, not averaged per replica. Prometheus extrapolates increases and accounts for counter resets; newly appearing series and missing scrapes may omit observations.

## Recording rules

The short-window rule group evaluates once per minute. It records eligible and failed request increases and normalized availability burn rate for 5m, 30m, 1h and 6h. The monthly group evaluates every five minutes. It records observed 30d availability, latency, remaining budgets, and scrape coverage. A remaining budget of 1 means all budget remains, 0 means exhausted, and a negative value means exceeded. Zero eligible traffic is excluded from ratios; missing telemetry is not healthy. The error allowance is 0.001 of eligible availability requests and 0.05 of observed latency samples.

Example: 100,000 eligible completed requests permit 100 failures at the reference availability objective. At 150 failures, observed availability is 99.85% and 50% of the initial error budget has been overspent. These are illustrative counts, not benchmark results.

## Multi-window availability burn alerts

| Alert | Long / short window | Both burn rates | Minimum eligible traffic (long / short) |
|---|---|---|---|
| Fast burn (critical) | 1h / 5m | >14.4x (1.44% failure ratio) | 100 / 20 |
| Slow burn (warning) | 6h / 30m | >6x (0.6% failure ratio) | 300 / 50 |

Both conditions must hold for two minutes. Under constant traffic, 14.4x for one hour consumes approximately 2% of a 30-day budget; 6x for six hours consumes approximately 5%. The independent short window reduces stale alerts after recovery. Low-volume thresholds are reference safeguards, not exact request-count guarantees. Latency has an observed monthly budget and the existing p95 alert; latency-specific burn alerts are not yet implemented.

For fast burn, inspect gateway and warehouse readiness, current deployment changes, HTTP failures and dependency health. For slow burn, investigate persistent degradation and review recent releases. Pause risky changes while an error budget is exhausted; prioritize restoration and review the incident lifecycle before closure. The reference local Alertmanager path can deliver firing/resolved notifications; no external on-call escalation schedule is configured.

## History and data-quality limitations

The Compose Prometheus reference now retains up to 35 days of samples, with a default 10GB TSDB retention-size setting (PROMETHEUS_RETENTION_SIZE). Whichever retention constraint applies first can remove historical data; disk needs additional headroom for WAL, head blocks and compaction. This setting is not a hard total-volume quota. Check storage and size appropriately before deploying.

The coverage ratio is the minimum successful scrape count among observed job instances divided by 172,800 expected samples (30 days at 15s). It is capped at 1; the reference history flag requires at least 95% of this nominal coverage. A zero flag or absent series means do not present observed 30d ratios as complete-window evidence. Even a positive flag is not proof of continuous or complete coverage: targets that disappeared, churned replicas, unobserved traffic and the existing static service discovery remain limitations. New deployments must accumulate history. The reference calculation assumes the existing 15-second scrape interval; adjust the coverage denominator if it changes. No end-user probe or production availability certification is implied.

Useful PromQL queries:
- sentinel:slo_availability:ratio30d
- sentinel:slo_availability_budget_remaining:ratio30d
- sentinel:slo_latency:ratio30d
- sentinel:slo_latency_budget_remaining:ratio30d
- sentinel:slo_history_sufficient:bool30d
- sentinel:slo_availability_burn:ratio5m

CI promtool fixtures cover fast/slow firing and recovery for each service, low volume, healthy traffic without a 5xx series, no eligible requests, multiple replicas, latency bucket labels, negative remaining budgets and insufficient scrape history. These are synthetic acceptance fixtures, not observed production traffic. Full 30-day collection, replica discovery, measured workload calibration and operational fault acceptance remain open.
