#!/usr/bin/env bash
# Disposable CI only. Prove that peers sharing backend networks cannot bypass edge auth.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
backend_ca="$(cat nginx/backend-tls/ca/ca.crt)"
for service in drift-engine llm-guard; do
  docker compose exec -T -e TEST_BACKEND_CA="$backend_ca" "$service" python - <<'PY'
import os
import socket
import ssl
import urllib.error
import urllib.request

host = "streamlit-dashboard"
with socket.create_connection((host, 8501), timeout=5):
    pass
context = ssl.create_default_context(cadata=os.environ["TEST_BACKEND_CA"])
try:
    with urllib.request.urlopen(
        f"https://{host}:8501/_stcore/health", context=context, timeout=5
    ) as response:
        raise AssertionError("network peer bypassed dashboard edge authentication")
except urllib.error.HTTPError as exc:
    assert exc.code in (400, 403), exc.code
except urllib.error.URLError as exc:
    assert isinstance(exc.reason, ssl.SSLError), exc
    assert not isinstance(exc.reason, ssl.SSLCertVerificationError), exc
print("Reachable dashboard backend denied peer without client certificate")
PY
done
edge=https://localhost:8501
ca=nginx/dashboard-auth/tls.crt
test "$(curl --max-time 10 --silent --show-error --cacert "$ca" -o /dev/null -w '%{http_code}' "$edge/")" = 401
curl --max-time 10 --fail --silent --show-error --cacert "$ca" --user "operator:$DASHBOARD_TEST_PASSWORD" "$edge/_stcore/health"
echo "Verified dashboard peer isolation through mutual TLS"
