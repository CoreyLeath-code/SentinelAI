# Optional authenticated monitoring access

Append `docker-compose.monitoring-access.yml` after the reviewed Compose profile. This overlay removes direct Prometheus host ports, requires TLS and Basic authentication at the Prometheus web server, and replaces the Grafana Prometheus datasource provisioning file. Grafana's browser listener is not made TLS by this overlay; retain loopback binding and use a separately reviewed TLS ingress before exposing it.

Provision the following files outside Git, under the ignored `monitoring/private/` directory. Use distinct credentials from application tokens and the Grafana administrator. Never reuse the disposable CI credentials.

- `prometheus/server.crt` and `prometheus/server.key`: a trusted server certificate with SAN DNS:prometheus and its private key.
- `prometheus/web.yml`: exporter-toolkit web configuration, with `tls_server_config.cert_file` and `key_file` pointing to /run/monitoring-private/server.crt and server.key, `min_version: TLS12`, and `basic_auth_users.grafana` set to a bcrypt password hash. Generate the hash with a trusted password tool, e.g. interactive htpasswd -nB grafana.
- `grafana/prometheus.yml`: datasource provisioning document using type prometheus, access proxy, url https://prometheus:9090, basicAuth true, basicAuthUser grafana, jsonData.tlsAuthWithCACert true, jsonData.tlsSkipVerify false, and secureJsonData.basicAuthPassword plus secureJsonData.tlsCACert containing the trusted CA PEM. Preserve the existing datasource UID/name when upgrading; review Grafana provisioning interpolation for literal dollar signs. Protect the file as a plaintext secret at rest.

Give only the container service users read access to their required private files (verify UID/GID against the exact images); do not mount the CA signing key. Keep the CA signing key offline. Store no actual credentials or private keys in source control. Review existing datasource references, back up Grafana state and test on a disposable environment before upgrades. Restart affected services after coordinated credential or certificate rotation.

The dedicated CI contract creates disposable trust material and checks unauthorized/wrong-password denial, verified TLS, an authenticated Prometheus query and a Grafana proxy query. It is not a full production or mTLS certification. Prometheus scrape-side credentials/transport, exporter traffic, Grafana browser TLS and deployment-specific authorization remain separately scoped. No vulnerability exception or release-gate relaxation.
