# Dashboard backend HTTPS — optional reference profile

Streamlit recommends production TLS termination at a reverse proxy rather than its built-in TLS configuration ([upstream guidance](https://docs.streamlit.io/develop/concepts/configuration/https-support)). The reference profile uses a separate NGINX proxy sharing the Streamlit network namespace. Streamlit binds only to 127.0.0.1:8502; the proxy serves TLS on 8501 using a certificate with DNS:streamlit-dashboard. The edge gateway retains Basic authentication and verifies the internal proxy certificate against the dedicated backend CA. Both HTTP and WebSocket forwarding preserve the original Host and strip Authorization before reaching Streamlit. No application-native TLS or verification bypass is used.

Provision nginx/backend-tls/dashboard/tls.crt and tls.key, signed by the existing backend CA at nginx/backend-tls/ca/ca.crt. Keep the private key restricted (0600, readable by the proxy master) and never mount the signing key. Use a distinct leaf key. Continue provisioning the dashboard edge certificate and htpasswd using the dashboard TLS guide.

```bash
docker compose -f docker-compose.yml -f docker-compose.dashboard-tls.yml -f docker-compose.dashboard-backend-tls.yml up -d --build dashboard-gateway
```

When composing the complete reference profile, apply database, API TLS, dashboard edge TLS, segmentation, AI backend TLS and ingestion backend TLS overlays in their documented order, then append the dashboard backend TLS overlay. Recreate both the backend proxy and Streamlit together when replacing the latter's network namespace. The local cleartext loopback hop is intentionally confined to the shared namespace; this is not process-to-process mutual TLS. Trusted network access to the backend proxy can still bypass edge Basic authentication; restrict membership and verify isolation before deployment. The proxy image uses the existing NGINX reference tag; exact digest review remains open. No Kubernetes or live cloud transport is changed.

The disposable CI job checks authenticated HTTPS health and page requests, unauthorized and wrong-password denial, a genuine authenticated WebSocket upgrade, absence of a published backend port, network reachability positive and negative controls, untrusted certificate and incorrect hostname rejection, and plaintext denial. The combined encrypted segmented profile has not yet been validated. CI must complete before this implementation is accepted.

## Verified individual contract

[PR #160](https://github.com/CoreyLeath-code/SentinelAI/pull/160) merged. The [dashboard backend TLS job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48338988078/job/148427850375) passed authenticated WebSocket upgrade, wrong-hostname denial and loopback isolation. The prior ingestion-port correction also passed the Go unit gate. At follow-up inspection 23 of 24 integration jobs had passed and Calico remained in progress; all five benchmark jobs passed. Codex reported no findings; CodeRabbit was rate-limited. The [combined encrypted segmented profile](encrypted-segmented-profile.md) adds a distinct integration contract.
