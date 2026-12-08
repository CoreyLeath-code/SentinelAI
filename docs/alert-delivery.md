# Local alert notification delivery

The opt-in Compose overlay connects the existing Prometheus outbox alerts to Alertmanager and an isolated local webhook receiver. The default Compose deployment is unchanged. Alertmanager groups by alert name and severity, waits five seconds for a group, uses a 15-second group interval and four-hour repeat interval, and requests resolved notifications. Its notification state uses a named volume; this is a single-instance reference deployment, not an HA cluster.

For the base reference profile, from the repository root with the usual environment configured:

```bash
docker compose -f docker-compose.yml -f docker-compose.alerting.yml up -d prometheus alertmanager alert-sink
docker compose -f docker-compose.yml -f docker-compose.alerting.yml logs --tail=100 alert-sink
```

Start the normal monitored services separately if they are not running. For the secure segmented profile, append docker-compose.alerting.yml and then docker-compose.alerting-segmented.yml after the existing security overlays in their documented order. The final overlay restores the segmented Prometheus network membership and removes its published port. Alertmanager and the sink have no published host ports and share an internal notification network with Prometheus. They do not contact external destinations.

The local demonstration sink accepts Alertmanager v4 webhooks at /alerts and emits aggregate counts only. It validates the complete batch before accepting it, bounds the body to 1 MiB and 512 alerts, and keeps at most 4096 recent transition fingerprints in memory. Deduplication uses fingerprint, start time and firing/resolved status, so repeated notifications for one activation do not increment the transition count while remembered. A new activation or recovery is distinct. This is bounded, process-local deduplication, not durable exactly-once delivery; restart or cache eviction may allow a duplicate. Alertmanager itself manages grouping and retry of transient failures; receiver HTTP success is not proof of human receipt. Do not use the test-only ALERT_SINK_FAIL_FIRST setting in normal operation.

The sink defaults to a loopback bind outside Compose; the overlay explicitly resolves the private alert-sink service address and rejects wildcard, public, multicast and link-local addresses. The CI fixture uses in-memory state and a private test-only POST /clear control instead of a shared temporary file. The sink is intentionally local, without authentication or TLS on its internal hop, and stores no raw payload or persistent delivery history. Restrict network access to trusted services. The alertmanager image is version-tagged; full digest pinning and scanning of monitoring components remain supply-chain work. External paging, email/Slack integrations, durable per-incident notification outbox, individual incident resolution notifications, escalation policy and operational audit are separate production tasks. A resolved Prometheus alert indicates its evaluated condition cleared, not that an operator resolved a particular database incident.

## CI evidence contract

The isolated CI overlay replaces only the scrape configuration with a disposable synthetic outbox metric source. It uses the same actual outbox rule and Alertmanager routing configuration, not a simulated Alertmanager client. CI validates configuration with promtool and amtool, checks the receiver's bounded deduplication, then starts real Prometheus, Alertmanager and the local receiver. The synthetic dead-letter metric causes an actual firing notification; the receiver intentionally rejects the first valid request with HTTP 503, and Alertmanager must retry successfully. Changing the metric to zero requires a distinct resolved notification. Neither notification service publishes a host port. CI removes the disposable volumes afterward. Do not apply the CI overlay or run destructive cleanup on a deployed environment.
