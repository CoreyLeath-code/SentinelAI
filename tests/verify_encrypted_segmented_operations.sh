#!/usr/bin/env bash
# CI fixture: verify operation paths, TLS and warehouse roles together.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
ca=nginx/api-tls/tls.crt
for endpoint in 8080/log 7070/drift 8000/summarize; do
  test "$(curl --max-time 10 --silent --show-error --cacert "$ca" -o /dev/null -w '%{http_code}' -X POST "https://localhost:$endpoint" -d '{}')" = 401
done
for port in 8080 7070 8000; do
  test "$(curl --max-time 10 --silent --show-error --cacert "$ca" -o /dev/null -w '%{http_code}' "https://localhost:$port/metrics")" = 404
done
test "$(curl --max-time 10 --silent --show-error --cacert "$ca" -o /dev/null -w '%{http_code}' https://localhost:8080/log \
  -H "Authorization: Bearer $INGESTION_BEARER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"event_id":"encrypted-segmented-ci","model_id":"ci","latency_ms":1,"status":"ok"}')" = 202
docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -Atc \
  "SELECT count(*) FROM inference_logs WHERE event_id='encrypted-segmented-ci'" | grep -qx 1
curl --max-time 20 --fail --silent --show-error --cacert "$ca" https://localhost:7070/drift \
  -H "Authorization: Bearer $DRIFT_BEARER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"model_id":"ci","feature_name":"latency","expected":[0.5,0.5],"actual":[0.5,0.5]}' \
  | python3 -c 'import json,sys; assert json.load(sys.stdin)["contract_version"] == 2'
curl --max-time 45 --fail --silent --show-error --cacert "$ca" https://localhost:8000/summarize \
  -H "Authorization: Bearer $GUARD_BEARER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"log_data":"synthetic latency event","persist":false}' \
  | python3 -c 'import json,sys; assert json.load(sys.stdin)["model_used"] == "stub"'
for service in llm-guard streamlit-dashboard; do
  case "$service" in
    llm-guard) expected=sentinel_guard ;;
    streamlit-dashboard) expected=sentinel_dashboard ;;
  esac
  docker compose exec -T "$service" python -c 'import os,sys,psycopg2; conn=psycopg2.connect(os.environ["DATABASE_URL"],connect_timeout=5); cur=conn.cursor(); cur.execute("SELECT current_user, ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()"); assert cur.fetchone() == (sys.argv[1],True); conn.close()' "$expected"
done
docker compose exec -T postgres psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 -Atc \
  "SELECT count(*) > 0 FROM pg_stat_activity a JOIN pg_stat_ssl s USING (pid) WHERE a.usename='sentinel_ingestion' AND s.ssl" | grep -qx t
echo "Verified encrypted API operations, durable ingestion and three TLS warehouse identities"
