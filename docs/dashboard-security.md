# Dashboard access and TLS

The reference Compose dashboard is published only through the NGINX authentication gateway on localhost:8501. The Streamlit container no longer publishes a host port. HTTP Basic authentication is suitable for isolated loopback development; do not send credentials over an untrusted plaintext network.

## Configure an operator

Install Apache htpasswd locally (apache2-utils on Debian/Ubuntu). From the repository root:

```bash
htpasswd -cB nginx/dashboard-auth/htpasswd operator
docker compose up -d --build dashboard-gateway
```

Use a strong unique password and enter it at the prompt. Open http://localhost:8501 and authenticate. Without valid credentials, access fails closed. Keep the directory readable by the NGINX worker, but restrict host access; the password file contains password hashes and must not be shared. Files inside nginx/dashboard-auth are ignored by Git. Do not pass real credentials on command lines or log them.

To add or rotate an operator, use htpasswd -B without -c (the -c flag truncates the existing file). Remove a user with htpasswd -D. Restart the gateway after changes to terminate existing authenticated WebSocket sessions.

## HTTPS

Provision a trusted certificate for the dashboard's DNS name and its private key as nginx/dashboard-auth/tls.crt and nginx/dashboard-auth/tls.key. Restrict the private key to its owner (0600); NGINX master must be able to read it. Use Compose v2.24.4 or later for the ports override tag.

```bash
docker compose -f docker-compose.yml -f docker-compose.dashboard-tls.yml up -d --build dashboard-gateway
```

The overlay defaults to loopback. Browse to the certificate's hostname using HTTPS on port 8501. Set DASHBOARD_TLS_BIND_ADDRESS to a specific trusted interface only after reviewing firewall and access policy. Do not disable certificate verification. The TLS listener accepts TLS 1.2/1.3 and has no plaintext fallback. Renew certificates and recreate the gateway when keys change.

## Boundaries and verification

- NGINX validates every new HTTP request and WebSocket handshake and removes Authorization before proxying.
- Local Docker network peers can still reach Streamlit directly. Treat that network as trusted until network segmentation is validated.
- The dashboard uses read-only database sessions but the configured role may retain write privileges; provision a separate SELECT-only account before production use.
- No OIDC, tenant RBAC, automatic certificate renewal or centralized audit trail is implemented.
- Only dashboard TLS is covered by this overlay. API, database, Grafana and Prometheus deployment TLS and network policies remain separate work.
- CI checks missing/incorrect credentials, authorized health access, absence of direct host port, and verified HTTPS using a disposable certificate. It does not establish production identity or browser-session correctness.
