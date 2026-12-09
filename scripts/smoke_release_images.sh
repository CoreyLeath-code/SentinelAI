#!/usr/bin/env bash
# Exercise four already-loaded images together without a rebuild or pull fallback.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
: "${RUNNER_TEMP:?}"
mode="${1:?candidate or registry}"
root="${2:?evidence directory}"
export COMPOSE_PROJECT_NAME=sentinel-release-smoke-ci
export POSTGRES_PASSWORD=ci-only-release-smoke
export DATABASE_URL=postgres://sentinel:ci-only-release-smoke@postgres:5432/sentinel?sslmode=disable
export GF_ADMIN_PASSWORD=ci-only-not-used
export INGESTION_BEARER_TOKEN=ci-ingestion-release-smoke-token-0000
export DRIFT_BEARER_TOKEN=ci-drift-release-smoke-token-0000000
export GUARD_BEARER_TOKEN=ci-guard-release-smoke-token-0000000
export SENTINELAI_BIND_ADDRESS=127.0.0.1
override="$RUNNER_TEMP/release-smoke-images.yml"
export COMPOSE_FILE="docker-compose.yml:docker-compose.api-tls.yml:docker-compose.dashboard-tls.yml:$override"
cleanup() {
  docker compose down --volumes --remove-orphans || true
  rm -f "$override" nginx/api-tls/tls.key nginx/api-tls/tls.crt nginx/dashboard-auth/htpasswd nginx/dashboard-auth/tls.key nginx/dashboard-auth/tls.crt
}
trap cleanup EXIT
printf 'services:\n' > "$override"
for service in ingestion-service drift-engine llm-guard streamlit-dashboard; do
  case "$mode" in
    candidate)
      dir="$root/candidate-$service-${GITHUB_SHA}"
      bash scripts/verify_release_candidate.sh "$service" "$dir"
      ref="sentinelai-candidate:$service"
      expected="$(cat "$dir/image-id.txt")"
      ;;
    registry)
      evidence="$root/$service.json"
      read -r ref expected < <(python3 - "$evidence" "$service" "$(git rev-parse HEAD)" <<'PY'
import json
import re
import sys
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text())
assert data["service"] == sys.argv[2] and data["source_commit"] == sys.argv[3]
ref, image_id = data["immutable_ref"], data["image_id"]
assert re.fullmatch(r"ghcr\.io/[a-z0-9_-]+/[a-z0-9_-]+@sha256:[a-f0-9]{64}", ref)
assert re.fullmatch(r"sha256:[a-f0-9]{64}", image_id)
print(ref, image_id)
PY
)
      docker pull "$ref"
      test "$(docker image inspect "$ref" --format '{{.Id}}')" = "$expected"
      ;;
    *) exit 2 ;;
  esac
  printf '  %s:\n    build: !reset null\n    image: "%s"\n    pull_policy: never\n' "$service" "$ref" >> "$override"
  printf '%s\n' "$expected" > "$RUNNER_TEMP/release-smoke-$service.id"
done
password="$(openssl rand -hex 24)"
echo "::add-mask::$password"
docker run --rm httpd:2.4-alpine htpasswd -nbB operator "$password" > nginx/dashboard-auth/htpasswd
chmod 644 nginx/dashboard-auth/htpasswd
for dir in nginx/api-tls nginx/dashboard-auth; do
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
    -addext subjectAltName=DNS:localhost -keyout "$dir/tls.key" -out "$dir/tls.crt"
  chmod 600 "$dir/tls.key"
done
docker compose up --no-build --wait --wait-timeout 240 ingestion-load-balancer ai-api-gateway dashboard-gateway
for service in ingestion-service drift-engine llm-guard streamlit-dashboard; do
  cid="$(docker compose ps -q "$service")"
  test -n "$cid"
  test "$(docker inspect "$cid" --format '{{.Image}}')" = "$(cat "$RUNNER_TEMP/release-smoke-$service.id")"
done
ca=nginx/api-tls/tls.crt
for port in 8080 7070 8000; do
  curl --retry 5 --retry-connrefused --max-time 10 --fail --silent --show-error --cacert "$ca" "https://localhost:$port/health"
done
for endpoint in 8080/log 7070/drift 8000/summarize; do
  test "$(curl --max-time 10 --silent --show-error --cacert "$ca" -o /dev/null -w '%{http_code}' -X POST "https://localhost:$endpoint" -d '{}')" = 401
done
test "$(curl --max-time 10 --silent --show-error --cacert "$ca" -o /dev/null -w '%{http_code}' https://localhost:8080/log \
  -H "Authorization: Bearer $INGESTION_BEARER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"event_id":"exact-release-smoke","model_id":"ci","latency_ms":1,"status":"ok"}')" = 202
docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -Atc \
  "SELECT count(*) FROM inference_logs WHERE event_id='exact-release-smoke'" | grep -qx 1
curl --max-time 20 --fail --silent --show-error --cacert "$ca" https://localhost:7070/drift \
  -H "Authorization: Bearer $DRIFT_BEARER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"model_id":"ci","feature_name":"latency","expected":[0.5,0.5],"actual":[0.5,0.5]}' \
  | python3 -c 'import json,sys; assert json.load(sys.stdin)["contract_version"] == 2'
curl --max-time 45 --fail --silent --show-error --cacert "$ca" https://localhost:8000/summarize \
  -H "Authorization: Bearer $GUARD_BEARER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"log_data":"synthetic release event","persist":false}' \
  | python3 -c 'import json,sys; assert json.load(sys.stdin)["summary"]'
curl --retry 5 --retry-connrefused --max-time 10 --fail --silent --show-error \
  --cacert nginx/dashboard-auth/tls.crt --user "operator:$password" https://localhost:8501/_stcore/health
test "$(curl --max-time 10 --silent --cacert nginx/dashboard-auth/tls.crt -o /dev/null -w '%{http_code}' https://localhost:8501/)" = 401
echo "Verified exact four-image release smoke ($mode)"
