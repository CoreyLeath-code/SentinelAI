#!/usr/bin/env bash
# Disposable CI monitoring access contract; never reuse its credentials.
set -euo pipefail
export POSTGRES_PASSWORD=ci-only-unused DATABASE_URL=postgres://sentinel:ci-only-unused@postgres:5432/sentinel
export GF_ADMIN_PASSWORD=ci-only-grafana-admin
dir=monitoring/private
test ! -e "$dir"
mkdir -p "$dir/prometheus" "$dir/grafana"
compose=(docker compose -f docker-compose.yml -f docker-compose.monitoring-access.yml -f "$dir/ci-ports.yml")
cleanup() {
  "${compose[@]}" down --volumes
  sudo rm -rf "$dir"
}
trap cleanup EXIT
cat > "$dir/ci-ports.yml" <<'YAML'
services:
  prometheus:
    ports: !override ["127.0.0.1:19090:9090"]
YAML
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=sentinel-ci-ca \
  -keyout "$dir/ca.key" -out "$dir/ca.crt" >/dev/null 2>&1
openssl req -newkey rsa:2048 -nodes -subj /CN=prometheus \
  -keyout "$dir/prometheus/server.key" -out "$dir/server.csr" >/dev/null 2>&1
printf 'subjectAltName=DNS:prometheus\nextendedKeyUsage=serverAuth\n' > "$dir/extensions"
openssl x509 -req -in "$dir/server.csr" -CA "$dir/ca.crt" -CAkey "$dir/ca.key" \
  -CAcreateserial -days 1 -extfile "$dir/extensions" -out "$dir/prometheus/server.crt" >/dev/null 2>&1
cat > "$dir/prometheus/web.yml" <<'YAML'
tls_server_config:
  cert_file: /run/monitoring-private/server.crt
  key_file: /run/monitoring-private/server.key
  min_version: TLS12
basic_auth_users:
  grafana: '$2y$10$4Id1USY2bP3W9gAvZpdAbOczbepm/T9RoN1EabMoV3KXUEwFSpkDW'
YAML
python3 - <<'PY'
import json
from pathlib import Path
root = Path("monitoring/private")
config = {"apiVersion": 1, "datasources": [{
    "name": "Prometheus", "uid": "sentinel-prometheus", "type": "prometheus",
    "access": "proxy", "url": "https://prometheus:9090", "isDefault": True,
    "editable": False, "basicAuth": True, "basicAuthUser": "grafana",
    "jsonData": {"tlsAuthWithCACert": True, "tlsSkipVerify": False},
    "secureJsonData": {"basicAuthPassword": "ci-only-monitor-password",
                       "tlsCACert": (root / "ca.crt").read_text()},
}]}
(root / "grafana/prometheus.yml").write_text(json.dumps(config))
PY
sudo chown -R 65534:65534 "$dir/prometheus"
sudo chmod 400 "$dir/prometheus/server.key" "$dir/prometheus/web.yml"
sudo chown 472:472 "$dir/grafana/prometheus.yml"
sudo chmod 400 "$dir/grafana/prometheus.yml"
"${compose[@]}" up -d prometheus grafana
curl_tls=(curl --noproxy '*' --silent --show-error --max-time 5 --cacert "$dir/ca.crt" --resolve prometheus:19090:127.0.0.1)
url=https://prometheus:19090
for attempt in $(seq 1 40); do
  if "${curl_tls[@]}" --fail -u grafana:ci-only-monitor-password "$url/-/ready" >/dev/null 2>&1 &&
     curl --silent --fail --max-time 5 http://127.0.0.1:3000/api/health >/dev/null; then
    break
  fi
  sleep 2
done
test "$("${curl_tls[@]}" -o /dev/null -w '%{http_code}' "$url/api/v1/query?query=vector(1)")" = 401
test "$("${curl_tls[@]}" -u grafana:wrong -o /dev/null -w '%{http_code}' "$url/api/v1/query?query=vector(1)")" = 401
"${curl_tls[@]}" --fail -u grafana:ci-only-monitor-password "$url/api/v1/query?query=vector(1)" | python3 -c 'import json,sys; assert json.load(sys.stdin)["status"] == "success"'
curl --silent --show-error --fail --max-time 15 -u admin:"$GF_ADMIN_PASSWORD" \
  'http://127.0.0.1:3000/api/datasources/proxy/uid/sentinel-prometheus/api/v1/query?query=vector(1)' | python3 -c 'import json,sys; assert json.load(sys.stdin)["data"]["result"][0]["value"][1] == "1"'
echo "Monitoring access contract passed: unauthorized requests denied, verified TLS and Grafana proxy query succeeded."
