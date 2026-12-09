#!/usr/bin/env bash
# Disposable hosted CI only. Verify credential replacement, not a zero-downtime rotation.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
: "${DASHBOARD_TEST_PASSWORD:?}"
old_ingestion="$INGESTION_BEARER_TOKEN"
old_drift="$DRIFT_BEARER_TOKEN"
old_guard="$GUARD_BEARER_TOKEN"
old_dashboard="$DASHBOARD_TEST_PASSWORD"
export INGESTION_BEARER_TOKEN="$(openssl rand -hex 32)"
export DRIFT_BEARER_TOKEN="$(openssl rand -hex 32)"
export GUARD_BEARER_TOKEN="$(openssl rand -hex 32)"
new_dashboard="$(openssl rand -hex 24)"
for secret in "$INGESTION_BEARER_TOKEN" "$DRIFT_BEARER_TOKEN" "$GUARD_BEARER_TOKEN" "$new_dashboard"; do
  echo "::add-mask::$secret"
done

# No database or volume replacement. Restart the gateways to establish fresh
# upstream connections after replacing the backend containers.
docker compose up -d --no-build --no-deps --force-recreate --wait --wait-timeout 180 ingestion-service drift-engine llm-guard
docker compose restart ingestion-load-balancer ai-api-gateway
docker run --rm httpd:2.4-alpine htpasswd -nbB operator "$new_dashboard" > nginx/dashboard-auth/htpasswd.new
chmod 644 nginx/dashboard-auth/htpasswd.new
mv nginx/dashboard-auth/htpasswd.new nginx/dashboard-auth/htpasswd
docker compose restart dashboard-gateway

ca=nginx/api-tls/tls.crt
for port in 8080 7070 8000; do
  curl --retry 10 --retry-delay 2 --retry-connrefused --max-time 10 --fail --silent --show-error --cacert "$ca" "https://localhost:$port/health" >/dev/null
done
status() {
  curl --max-time 20 --silent --show-error --cacert "$ca" -o /dev/null -w '%{http_code}' \
    -H "Authorization: Bearer $2" -H 'Content-Type: application/json' -d "$3" "https://localhost:$1"
}
ingestion_body='{"event_id":"rotated-credentials-ci","model_id":"ci","latency_ms":1,"status":"ok"}'
drift_body='{"model_id":"ci","feature_name":"latency","expected":[0.5,0.5],"actual":[0.5,0.5]}'
guard_body='{"log_data":"synthetic credential rotation event","persist":false}'
test "$(status 8080/log "$old_ingestion" "$ingestion_body")" = 401
test "$(status 7070/drift "$old_drift" "$drift_body")" = 401
test "$(status 8000/summarize "$old_guard" "$guard_body")" = 401
test "$(status 8080/log "$DRIFT_BEARER_TOKEN" "$ingestion_body")" = 401
test "$(status 7070/drift "$GUARD_BEARER_TOKEN" "$drift_body")" = 401
test "$(status 8000/summarize "$INGESTION_BEARER_TOKEN" "$guard_body")" = 401
# The rejected ingestion attempts must not create a warehouse event.
docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -Atc \
  "SELECT count(*) FROM inference_logs WHERE event_id='rotated-credentials-ci'" | grep -qx 0
test "$(status 8080/log "$INGESTION_BEARER_TOKEN" "$ingestion_body")" = 202
test "$(status 7070/drift "$DRIFT_BEARER_TOKEN" "$drift_body")" = 200
test "$(status 8000/summarize "$GUARD_BEARER_TOKEN" "$guard_body")" = 200
docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -Atc \
  "SELECT count(*) FROM inference_logs WHERE event_id IN ('encrypted-segmented-ci','rotated-credentials-ci')" | grep -qx 2
edge=https://localhost:8501/_stcore/health
curl --retry 10 --retry-delay 2 --retry-connrefused --max-time 10 --fail --silent --show-error \
  --cacert nginx/dashboard-auth/tls.crt --user "operator:$new_dashboard" "$edge" >/dev/null
test "$(curl --max-time 10 --silent --show-error --cacert nginx/dashboard-auth/tls.crt --user "operator:$old_dashboard" -o /dev/null -w '%{http_code}' "$edge")" = 401
DASHBOARD_TEST_PASSWORD="$new_dashboard" bash tests/verify_segmented_dashboard_mtls.sh
echo "Verified three retired bearer tokens, three cross-service denials, retired dashboard password, replacement credentials and preserved warehouse events"
