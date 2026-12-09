#!/usr/bin/env bash
# CI-only disposable TLS contract. Never execute against an existing stack.
set -euo pipefail
: "${RUNNER_TEMP:?GitHub runner temporary directory required}"
: "${GITHUB_ACTIONS:?CI only}"
export COMPOSE_PROJECT_NAME=sentinel-ai-backend-tls-ci
export COMPOSE_FILE=docker-compose.yml:docker-compose.api-tls.yml:docker-compose.ai-backend-tls.yml
base=nginx/backend-tls
entries=(drift:drift-engine guard:llm-guard)
if [[ "${TEST_INGESTION_BACKEND_TLS:-false}" == true ]]; then
  export COMPOSE_FILE="$COMPOSE_FILE:docker-compose.ingestion-backend-tls.yml"
  entries+=(ingestion:ingestion-service)
fi
cleanup() {
  docker compose down --volumes --remove-orphans
  rm -rf "$base" nginx/api-tls/tls.crt nginx/api-tls/tls.key
}
trap cleanup EXIT
mkdir -p "$base"/{ca,drift,guard}
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost -keyout nginx/api-tls/tls.key -out nginx/api-tls/tls.crt
chmod 600 nginx/api-tls/tls.key
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=SentinelAI-backend-CI \
  -addext basicConstraints=critical,CA:TRUE -keyout "$RUNNER_TEMP/backend-ca.key" -out "$base/ca/ca.crt"
for entry in "${entries[@]}"; do
  dir=${entry%:*}
  host=${entry#*:}
  mkdir -p "$base/$dir"
  openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$host" \
    -keyout "$base/$dir/tls.key" -out "$RUNNER_TEMP/$dir.csr"
  printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$host" > "$RUNNER_TEMP/$dir.ext"
  openssl x509 -req -in "$RUNNER_TEMP/$dir.csr" -CA "$base/ca/ca.crt" \
    -CAkey "$RUNNER_TEMP/backend-ca.key" -CAcreateserial -days 1 \
    -extfile "$RUNNER_TEMP/$dir.ext" -out "$base/$dir/tls.crt"
  sudo chgrp 10001 "$base/$dir/tls.key"
  chmod 640 "$base/$dir/tls.key"
  chmod 644 "$base/$dir/tls.crt"
done
chmod 644 "$base/ca/ca.crt" "$base"/{drift,guard}/tls.crt
docker compose up --build --wait --wait-timeout 180 ingestion-load-balancer ai-api-gateway prometheus streamlit-dashboard
if [[ "${TEST_INGESTION_BACKEND_TLS:-false}" == true ]]; then
  docker compose exec -T ingestion-service /app/sentinel-ingestion tls-ready
  curl --retry 5 --retry-connrefused --fail --silent --show-error --cacert nginx/api-tls/tls.crt https://localhost:8080/ready
  test "$(curl --silent --cacert nginx/api-tls/tls.crt -o /dev/null -w '%{http_code}' -X POST https://localhost:8080/log -d '{}')" = 401
  test "$(curl --silent --cacert nginx/api-tls/tls.crt -o /dev/null -w '%{http_code}' -X POST https://localhost:8080/log -H "Authorization: Bearer $INGESTION_BEARER_TOKEN" -H 'Content-Type: application/json' -d '{"event_id":"backend-tls-ci","model_id":"ci","latency_ms":1,"status":"ok"}')" = 202
  docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM inference_logs WHERE event_id='backend-tls-ci'" | grep -qx 1
  test "$(curl --silent --cacert nginx/api-tls/tls.crt -o /dev/null -w '%{http_code}' https://localhost:8080/metrics)" = 404
  docker compose exec -T streamlit-dashboard python - <<'PY'
import os
import requests
url = os.environ["INGESTION_URL"]
assert requests.get(url + "/health", timeout=5).status_code == 200
try:
    response = requests.get(url.replace("https://", "http://") + "/health", timeout=5)
except requests.RequestException:
    pass
else:
    assert not response.ok, "plaintext unexpectedly accepted"
try:
    requests.get(url + "/health", verify=requests.certs.where(), timeout=5)
except requests.exceptions.SSLError:
    pass
else:
    raise AssertionError("untrusted ingestion certificate unexpectedly accepted")
PY
  for attempt in $(seq 1 30); do
    if curl --fail --silent http://127.0.0.1:9090/api/v1/targets | python3 -c 'import json,sys; targets=json.load(sys.stdin)["data"]["activeTargets"]; assert any(t["labels"]["job"]=="ingestion-service" and t["health"]=="up" and t["scrapeUrl"].startswith("https://") for t in targets)'; then
      echo "Verified HTTPS ingestion monitoring"
      break
    fi
    test "$attempt" -lt 30
    sleep 2
  done
  cp nginx/ingestion-backend-tls.conf "$RUNNER_TEMP/ingestion-backend-tls.original"
  sed 's/proxy_ssl_name ingestion-service;/proxy_ssl_name wrong.invalid;/' "$RUNNER_TEMP/ingestion-backend-tls.original" > nginx/ingestion-backend-tls.conf
  docker compose exec -T ingestion-load-balancer nginx -s reload
  for attempt in $(seq 1 15); do
    if test "$(curl --silent --cacert nginx/api-tls/tls.crt -o /dev/null -w '%{http_code}' https://localhost:8080/health)" = 502; then
      echo "Ingestion gateway refused wrong backend hostname"
      break
    fi
    test "$attempt" -lt 15
    sleep 1
  done
  cat "$RUNNER_TEMP/ingestion-backend-tls.original" > nginx/ingestion-backend-tls.conf
  docker compose exec -T ingestion-load-balancer nginx -s reload
fi
for port in 7070 8000; do
  curl --retry 5 --retry-connrefused --fail --silent --show-error --cacert nginx/api-tls/tls.crt "https://localhost:$port/health"
  test "$(curl --silent --cacert nginx/api-tls/tls.crt -o /dev/null -w '%{http_code}' "https://localhost:$port/metrics")" = 404
done
for endpoint in 7070/drift 8000/summarize; do
  test "$(curl --silent --cacert nginx/api-tls/tls.crt -o /dev/null -w '%{http_code}' -X POST "https://localhost:$endpoint" -d '{}')" = 401
done
curl --fail --silent --show-error --cacert nginx/api-tls/tls.crt https://localhost:7070/drift \
  -H "Authorization: Bearer $DRIFT_BEARER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"model_id":"ci","feature_name":"latency","expected":[0.5,0.5],"actual":[0.5,0.5]}' | python3 -c 'import json,sys; assert json.load(sys.stdin)["contract_version"] == 2'
docker compose exec -T streamlit-dashboard python - <<'PY'
import os
import requests
for env in ("DRIFT_ENGINE_URL", "LLM_GUARD_URL"):
    url = os.environ[env]
    assert requests.get(url + "/health", timeout=5).status_code == 200
    try:
        requests.get(url.replace("https://", "http://") + "/health", timeout=5)
    except requests.RequestException:
        pass
    else:
        raise AssertionError("plaintext unexpectedly accepted")
    try:
        requests.get(url + "/health", verify=requests.certs.where(), timeout=5)
    except requests.exceptions.SSLError:
        pass
    else:
        raise AssertionError("untrusted certificate unexpectedly accepted")
PY
# Verify both monitored targets are healthy using the actual Prometheus server.
for attempt in $(seq 1 30); do
  if curl --fail --silent 'http://127.0.0.1:9090/api/v1/targets' | python3 -c 'import json,sys; targets=json.load(sys.stdin)["data"]["activeTargets"]; assert {t["labels"]["job"] for t in targets if t["health"]=="up"} >= {"drift-engine","llm-guard"}'; then
    echo "Verified HTTPS monitoring for both AI backends"
    break
  fi
  test "$attempt" -lt 30
  sleep 2
done
# Verify the running gateway configuration, then deliberately change the expected name.
config=$(docker compose exec -T ai-api-gateway nginx -T 2>&1)
grep -Fq 'proxy_ssl_verify on;' <<< "$config"
cp nginx/ai-api-backend-tls.conf "$RUNNER_TEMP/ai-api-backend-tls.original"
sed 's/proxy_ssl_name drift-engine;/proxy_ssl_name wrong.invalid;/' "$RUNNER_TEMP/ai-api-backend-tls.original" > nginx/ai-api-backend-tls.conf
docker compose exec -T ai-api-gateway nginx -s reload
for attempt in $(seq 1 15); do
  if test "$(curl --silent --cacert nginx/api-tls/tls.crt -o /dev/null -w '%{http_code}' https://localhost:7070/health)" = 502; then
    echo 'Gateway refused wrong backend hostname'
    break
  fi
  test "$attempt" -lt 15
  sleep 1
done
cat "$RUNNER_TEMP/ai-api-backend-tls.original" > nginx/ai-api-backend-tls.conf
docker compose exec -T ai-api-gateway nginx -s reload
# Test certificate identity verification directly using the same CA and actual backend.
docker compose exec -T drift-engine python - <<'PY'
import socket
import ssl
context = ssl.create_default_context(cafile="/run/backend-ca/ca.crt")
with socket.create_connection(("drift-engine", 7070), timeout=5) as conn:
    try:
        with context.wrap_socket(conn, server_hostname="wrong.invalid"):
            raise AssertionError("wrong hostname unexpectedly accepted")
    except ssl.SSLCertVerificationError:
        pass
PY
echo "Verified AI backend TLS, trust, authentication and monitoring"
