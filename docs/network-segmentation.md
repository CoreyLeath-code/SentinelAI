# Segmented secure reference deployment

Apply this overlay last, after the database roles, PostgreSQL TLS, API TLS and dashboard TLS overlays. Follow their certificate and credential setup guides first. Requires Compose v2.24.4+.

```bash
docker compose -f docker-compose.yml \
  -f docker-compose.database-roles.yml \
  -f docker-compose.postgres-tls.yml \
  -f docker-compose.api-tls.yml \
  -f docker-compose.dashboard-tls.yml \
  -f docker-compose.segmented.yml up -d --build
```

| Network | Members / purpose |
|---|---|
| db-ingestion | PostgreSQL and ingestion |
| db-guard | PostgreSQL and LLM Guard |
| db-dashboard | PostgreSQL and dashboard |
| db-provision | PostgreSQL and one-shot role provisioner |
| ingestion-plane | Ingestion, gateway, dashboard and Prometheus |
| drift-plane | Drift, AI gateway, dashboard and Prometheus |
| guard-plane | Guard, AI gateway, dashboard and Prometheus |
| gateway-metrics / exporter-metrics | Gateway status exporter and private scrape path |
| monitoring-plane | Prometheus and Grafana |
| dashboard-edge | Dashboard and its browser gateway |
| api-edge / browser-edge / grafana-edge | Separate non-internal bridges for host ingress |

All backend networks are internal. PostgreSQL, drift, Guard, dashboard and Prometheus have no direct published host ports. Grafana is bound to loopback, with existing login protection; it is not a public TLS endpoint. API and dashboard gateways retain their configured TLS ports. Firehose is explicitly disabled in this isolated reference profile. External Ollama and AWS require separate reviewed egress connectivity; Guard can use its existing stub fallback. Do not attach application services to a shared external bridge merely to regain connectivity.

This is container-network segmentation, not a per-port firewall or service mesh. Shared application planes allow members to reach one another; API bearer authentication remains essential. Prometheus, dashboard and gateways are multi-homed trusted workloads; their compromise can affect multiple planes. Gateway-to-backend HTTP and monitoring traffic remain plaintext on internal networks. Restrict Docker daemon/host access. Do not claim Kubernetes or production isolation from this Compose test.

The combined CI contract checks actual network memberships, internal flags, host ports, forbidden drift-to-warehouse TCP paths, HTTPS health, database readiness and four private Prometheus targets. Existing volumes are preserved; back up before changing a running deployment. Do not use down --volumes for migration or rollback.
