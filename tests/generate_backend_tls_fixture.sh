#!/usr/bin/env bash
# Disposable CI only; do not use these fixtures in any deployment.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
: "${RUNNER_TEMP:?runner temporary directory required}"
base=nginx/backend-tls
mkdir -p "$base"/{ca,drift,guard,ingestion,dashboard}
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=SentinelAI-combined-CI-CA \
  -addext basicConstraints=critical,CA:TRUE \
  -keyout "$RUNNER_TEMP/combined-backend-ca.key" -out "$base/ca/ca.crt"
chmod 644 "$base/ca/ca.crt"
for entry in drift:drift-engine guard:llm-guard ingestion:ingestion-service dashboard:streamlit-dashboard; do
  dir=${entry%:*}
  host=${entry#*:}
  openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$host" \
    -keyout "$base/$dir/tls.key" -out "$RUNNER_TEMP/combined-backend-$dir.csr"
  printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$host" > "$RUNNER_TEMP/combined-backend-$dir.ext"
  openssl x509 -req -in "$RUNNER_TEMP/combined-backend-$dir.csr" -CA "$base/ca/ca.crt" \
    -CAkey "$RUNNER_TEMP/combined-backend-ca.key" -CAcreateserial -days 1 \
    -extfile "$RUNNER_TEMP/combined-backend-$dir.ext" -out "$base/$dir/tls.crt"
  chmod 644 "$base/$dir/tls.crt"
  if [[ "$dir" == dashboard ]]; then
    chmod 600 "$base/$dir/tls.key"
  else
    sudo chgrp 10001 "$base/$dir/tls.key"
    chmod 640 "$base/$dir/tls.key"
  fi
done
