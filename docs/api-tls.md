# API HTTPS deployment overlay

The optional API TLS overlay protects the three reference application API listeners. Compose v2.24.4+ is required. The base Compose file retains loopback HTTP for isolated development.

Provision a certificate trusted by the intended clients for the API hostname, including the certificate chain if required, and private key in nginx/api-tls/tls.crt and nginx/api-tls/tls.key. Set key permissions to 0600, keep the directory private, and ensure the NGINX master can read it. Certificate and private key files are ignored by Git. Generate independent bearer tokens (openssl rand -hex 32) and configure INGESTION_BEARER_TOKEN, DRIFT_BEARER_TOKEN and GUARD_BEARER_TOKEN in the ignored .env file. The overlay forces required authentication mode, even when the base environment specifies local mode.

```bash
docker compose -f docker-compose.yml -f docker-compose.api-tls.yml up -d --build ingestion-load-balancer ai-api-gateway
```

| HTTPS port | Allowed paths |
|---|---|
| 8080 | /log, /health, /ready |
| 7070 | /drift, /health, /ready |
| 8000 | /summarize, /health |

Use HTTPS with certificate verification, and the appropriate service token on POST requests. Do not use curl -k or expose plaintext endpoints. The default host binding is loopback; set API_TLS_BIND_ADDRESS only to a reviewed interface with appropriate firewall controls. TLS 1.2 and 1.3 are allowed; there is no HTTP success fallback. The public allowlists exclude /metrics, /docs, /openapi.json and /nginx_status. The Python backends also disable generated OpenAPI, Swagger and ReDoc routes; see the [reference route inventory](http-route-threat-model.md). Private monitoring and health requests remain available on the trusted Docker network. Ingestion write retries remain disabled; drift and guard have gateway body and rate limits.

Combine with docker-compose.database-roles.yml and docker-compose.dashboard-tls.yml by supplying both additional -f arguments for their separate controls. Use their setup guides before doing so. Recreate the gateways when rotating certificates. Verify the certificate hostname and client trust chain after renewal. This overlay removes direct drift and guard host mappings; it does not implement encryption between gateways and backend services, PostgreSQL TLS, Grafana/Prometheus TLS, mTLS, identity-provider authorization, or complete network segmentation. These are remaining production tasks. No production certificate or live deployment is provisioned by CI.
