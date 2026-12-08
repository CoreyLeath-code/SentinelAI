# PostgreSQL verified TLS overlay

The optional TLS overlay must be applied after the dedicated database-role overlay. It preserves the existing named data volume, provisions restricted roles over verified TLS, and removes the PostgreSQL host port mapping. All TCP database connections must use TLS and SCRAM authentication. Application clients use sslmode=verify-full and trust only the configured CA.

## Setup

1. Back up the dedicated warehouse and stop application writers before changing its configuration. Use the independent passwords described in [database-roles.md](database-roles.md).
2. Obtain a server certificate with DNS subject alternative name postgres, issued by a trusted CA. Store the certificate and any intermediate chain as docker/postgres-tls/server/server.crt, its unencrypted private key as docker/postgres-tls/server/server.key (mode 0600), and the CA certificate as docker/postgres-tls/ca/ca.crt. Keep the CA private key elsewhere. The CA certificate must be readable by the non-root application accounts. These local files are ignored by Git.
3. Start the warehouse and applications using Compose v2.24.4 or later:

```bash
docker compose -f docker-compose.yml \
  -f docker-compose.database-roles.yml \
  -f docker-compose.postgres-tls.yml up -d --build
```

The server entrypoint copies the private key and certificate into a private runtime tmpfs with PostgreSQL ownership and mode 0600; only the server receives the server-key mount. The role provisioner and application services mount the public CA directory, not the server private key. TLS 1.2 or newer is required. Non-TLS TCP connections are rejected by the supplied pg_hba.conf.

The server's local Unix socket uses trust authentication for container-local initialization and administration. Restrict container exec and Docker daemon access to trusted administrators. Do not mount the database socket into other services. Existing volumes with non-SCRAM administrative passwords may require a controlled password migration before applying the overlay. The original pg_hba.conf in the volume is not overwritten. This profile assumes a dedicated database and trusted container administration, not a shared or multi-tenant database.

## Verification and rotation

The CI job exercises TLS negotiation, hostname/CA verification, plaintext rejection, private port mapping, the existing SQL permission contract, and restricted service connection identities. It uses disposable certificates only; no actual production certificate is issued.

For renewal, replace the server certificate and key and CA bundle as appropriate; coordinate trust changes, then recreate the PostgreSQL container and affected clients. Verify readiness and certificate trust, and keep a known-good backup. Never delete the data volume to rotate credentials. Apply the API and dashboard TLS overlays separately if needed.

Remaining scope: gateway-to-backend encryption, monitoring-plane access, workload network policies, managed secrets, certificate lifecycle automation, and staging/production rollout validation. This overlay is optional; the original base Compose profile remains an isolated development configuration.
