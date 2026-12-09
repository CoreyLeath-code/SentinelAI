#!/usr/bin/env bash
# Dedicated, disposable gateway client trust hierarchy. Never use in deployment.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
: "${RUNNER_TEMP:?runner temporary directory required}"
base=nginx/backend-tls
mkdir -p "$base"/{dashboard-client-ca,dashboard-client}
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=SentinelAI-dashboard-client-CI \
  -addext basicConstraints=critical,CA:TRUE -keyout "$RUNNER_TEMP/dashboard-client-ca.key" \
  -out "$base/dashboard-client-ca/ca.crt"
printf 'extendedKeyUsage=clientAuth\nkeyUsage=critical,digitalSignature\n' > "$RUNNER_TEMP/dashboard-client.ext"
for name in tls untrusted; do
  openssl req -new -newkey rsa:2048 -nodes -subj /CN=dashboard-gateway \
    -keyout "$base/dashboard-client/$name.key" -out "$RUNNER_TEMP/dashboard-client-$name.csr"
  if [[ "$name" == tls ]]; then
    ca="$base/dashboard-client-ca/ca.crt"
    key="$RUNNER_TEMP/dashboard-client-ca.key"
  else
    ca="$base/ca/ca.crt"
    key="${DASHBOARD_SERVER_CA_KEY:-$RUNNER_TEMP/dashboard-ca.key}"
  fi
  openssl x509 -req -in "$RUNNER_TEMP/dashboard-client-$name.csr" -CA "$ca" -CAkey "$key" \
    -CAcreateserial -days 1 -extfile "$RUNNER_TEMP/dashboard-client.ext" \
    -out "$base/dashboard-client/$name.crt"
  chmod 600 "$base/dashboard-client/$name.key"
  chmod 644 "$base/dashboard-client/$name.crt"
done
chmod 644 "$base/dashboard-client-ca/ca.crt"
