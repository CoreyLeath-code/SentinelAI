#!/usr/bin/env bash
# Disposable hosted-runner contract; do not run against an existing stack.
set -euo pipefail
: "${RUNNER_TEMP:?runner temporary directory required}"
test "${GITHUB_ACTIONS:-}" = true
export COMPOSE_PROJECT_NAME=sentinel-dashboard-backend-tls-ci
export COMPOSE_FILE=docker-compose.yml:docker-compose.dashboard-tls.yml:docker-compose.dashboard-backend-tls.yml
base=nginx/backend-tls
if [[ "${TEST_DASHBOARD_MTLS:-false}" == true ]]; then
  export COMPOSE_FILE="$COMPOSE_FILE:docker-compose.dashboard-backend-mtls.yml"
fi
cleanup() {
  docker compose down --volumes --remove-orphans
  rm -rf "$base" nginx/dashboard-auth/htpasswd nginx/dashboard-auth/tls.crt nginx/dashboard-auth/tls.key
}
trap cleanup EXIT
mkdir -p "$base"/{ca,dashboard}
password="$(openssl rand -hex 24)"
echo "::add-mask::$password"
export DASHBOARD_TEST_PASSWORD="$password"
docker run --rm httpd:2.4-alpine htpasswd -nbB operator "$password" > nginx/dashboard-auth/htpasswd
chmod 644 nginx/dashboard-auth/htpasswd
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost -keyout nginx/dashboard-auth/tls.key -out nginx/dashboard-auth/tls.crt
chmod 600 nginx/dashboard-auth/tls.key
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=SentinelAI-dashboard-CI \
  -addext basicConstraints=critical,CA:TRUE -keyout "$RUNNER_TEMP/dashboard-ca.key" -out "$base/ca/ca.crt"
openssl req -new -newkey rsa:2048 -nodes -subj /CN=streamlit-dashboard \
  -keyout "$base/dashboard/tls.key" -out "$RUNNER_TEMP/dashboard.csr"
printf 'subjectAltName=DNS:streamlit-dashboard\nextendedKeyUsage=serverAuth\n' > "$RUNNER_TEMP/dashboard.ext"
openssl x509 -req -in "$RUNNER_TEMP/dashboard.csr" -CA "$base/ca/ca.crt" \
  -CAkey "$RUNNER_TEMP/dashboard-ca.key" -CAcreateserial -days 1 \
  -extfile "$RUNNER_TEMP/dashboard.ext" -out "$base/dashboard/tls.crt"
chmod 600 "$base/dashboard/tls.key"
chmod 644 "$base/dashboard/tls.crt" "$base/ca/ca.crt"
if [[ "${TEST_DASHBOARD_MTLS:-false}" == true ]]; then
  bash tests/generate_dashboard_client_tls_fixture.sh
fi
docker compose up --build --wait --wait-timeout 180 dashboard-gateway
edge=https://localhost:8501
ca=nginx/dashboard-auth/tls.crt
for attempt in $(seq 1 30); do
  if curl --fail --silent --cacert "$ca" --user "operator:$password" "$edge/_stcore/health"; then break; fi
  test "$attempt" -lt 30
  sleep 2
done
test "$(curl --silent --cacert "$ca" -o /dev/null -w '%{http_code}' "$edge/")" = 401
test "$(curl --silent --cacert "$ca" -o /dev/null -w '%{http_code}' --user operator:incorrect "$edge/")" = 401
curl --fail --silent --cacert "$ca" --user "operator:$password" "$edge/" > /dev/null
test -z "$(docker port "$(docker compose ps -q streamlit-dashboard)")"
# Check from the edge gateway's network namespace that only the TLS proxy is reachable.
docker compose exec -T dashboard-gateway sh -ec 'nc -z -w 2 streamlit-dashboard 8501; if nc -z -w 2 streamlit-dashboard 8502; then exit 1; fi'
# Exercise a genuine authenticated WebSocket upgrade, without weakening origin policy.
python3 - <<'PY'
import base64
import http.client
import os
import ssl

ctx = ssl.create_default_context(cafile="nginx/dashboard-auth/tls.crt")
credentials = base64.b64encode(("operator:" + os.environ["DASHBOARD_TEST_PASSWORD"]).encode()).decode()
for authorized in (False, True):
    conn = http.client.HTTPSConnection("localhost", 8501, context=ctx, timeout=10)
    headers = {
        "Connection": "Upgrade",
        "Upgrade": "websocket",
        "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode(),
        "Sec-WebSocket-Version": "13",
        "Sec-WebSocket-Protocol": "streamlit",
        "Origin": "https://localhost:8501",
    }
    if authorized:
        headers["Authorization"] = "Basic " + credentials
    conn.request("GET", "/_stcore/stream", headers=headers)
    response = conn.getresponse()
    assert response.status == (101 if authorized else 401), response.status
    conn.close()
print("Verified authenticated dashboard WebSocket upgrade")
PY
docker compose exec -T streamlit-dashboard python - <<'PY'
import ssl
import urllib.request
from urllib.error import URLError, HTTPError

try:
    with urllib.request.urlopen("http://streamlit-dashboard:8501/_stcore/health", timeout=5) as response:
        assert response.status != 200, "plaintext unexpectedly accepted"
except (URLError, HTTPError, ConnectionError):
    pass
try:
    urllib.request.urlopen("https://streamlit-dashboard:8501/_stcore/health", context=ssl.create_default_context(), timeout=5)
except URLError as exc:
    assert isinstance(exc.reason, ssl.SSLCertVerificationError), exc
else:
    raise AssertionError("untrusted backend certificate unexpectedly accepted")
PY
gateway_config=nginx/dashboard-gateway-backend-tls.conf
if [[ "${TEST_DASHBOARD_MTLS:-false}" == true ]]; then
  gateway_config=nginx/dashboard-gateway-backend-mtls.conf
fi
cp "$gateway_config" "$RUNNER_TEMP/dashboard-gateway.original"
sed 's/proxy_ssl_name streamlit-dashboard;/proxy_ssl_name wrong.invalid;/' "$RUNNER_TEMP/dashboard-gateway.original" > "$gateway_config"
docker compose exec -T dashboard-gateway nginx -s reload
for attempt in $(seq 1 15); do
  if test "$(curl --silent --cacert "$ca" --user "operator:$password" -o /dev/null -w '%{http_code}' "$edge/_stcore/health")" = 502; then
    echo "Dashboard gateway refused wrong backend hostname"
    break
  fi
  test "$attempt" -lt 15
  sleep 1
done
cat "$RUNNER_TEMP/dashboard-gateway.original" > "$gateway_config"
docker compose exec -T dashboard-gateway nginx -s reload
echo "Verified dashboard backend TLS and loopback isolation"
if [[ "${TEST_DASHBOARD_MTLS:-false}" == true ]]; then
  docker compose exec -T -e TEST_BACKEND_CA="$(cat "$base/ca/ca.crt")" streamlit-dashboard python - <<'PY'
import os
import ssl
import urllib.error
import urllib.request

context = ssl.create_default_context(cadata=os.environ["TEST_BACKEND_CA"])
try:
    with urllib.request.urlopen("https://streamlit-dashboard:8501/_stcore/health", context=context, timeout=5) as response:
        raise AssertionError("backend accepted client without certificate")
except urllib.error.HTTPError as exc:
    assert exc.code in (400, 403), exc.code
except urllib.error.URLError as exc:
    assert isinstance(exc.reason, ssl.SSLError), exc
print("Backend rejected a peer without a client certificate")
PY
  # Ensure the earlier wrong-server-name test has recovered before testing client trust.
  for attempt in $(seq 1 15); do
    if curl --fail --silent --cacert "$ca" --user "operator:$password" "$edge/_stcore/health"; then break; fi
    test "$attempt" -lt 15
    sleep 1
  done
  config=nginx/dashboard-gateway-backend-mtls.conf
  cp "$config" "$RUNNER_TEMP/dashboard-mtls.original"
  sed -e 's@/run/dashboard-client/tls.crt@/run/dashboard-client/untrusted.crt@' \
      -e 's@/run/dashboard-client/tls.key@/run/dashboard-client/untrusted.key@' \
      "$RUNNER_TEMP/dashboard-mtls.original" > "$config"
  docker compose exec -T dashboard-gateway nginx -s reload
  for attempt in $(seq 1 15); do
    status="$(curl --silent --cacert "$ca" --user "operator:$password" -o /dev/null -w '%{http_code}' "$edge/_stcore/health")"
    if [[ "$status" == 400 || "$status" == 403 || "$status" == 502 ]]; then
      echo "Backend rejected gateway certificate from an unrelated CA"
      break
    fi
    test "$attempt" -lt 15
    sleep 1
  done
  cat "$RUNNER_TEMP/dashboard-mtls.original" > "$config"
  docker compose exec -T dashboard-gateway nginx -s reload
  for attempt in $(seq 1 15); do
    if curl --fail --silent --cacert "$ca" --user "operator:$password" "$edge/_stcore/health"; then break; fi
    test "$attempt" -lt 15
    sleep 1
  done
  echo "Verified dashboard mutual TLS and client trust recovery"
fi
