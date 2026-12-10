#!/usr/bin/env bash
# Evaluate a different supported Python runtime family without changing production defaults.
set -euo pipefail
service="${1:?service required}"
case "$service" in drift-engine|llm-guard|streamlit-dashboard) ;; *) exit 2 ;; esac
out="$PWD/alpine-comparison"
mkdir -p "$out/default" "$out/candidate"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/cache" "$tmp/context"
scanner='aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
default=sentinelai-alpine-eval:default
candidate=sentinelai-alpine-eval:candidate
source_tag=python:3.11-alpine
git rev-parse HEAD > "$out/source-commit.txt"
docker pull "$scanner"
scanner_user=(--user "$(id -u):$(id -g)" --env HOME=/tmp)
docker run --rm --pull=never "${scanner_user[@]}" -v "$tmp/cache:/cache" "$scanner" --cache-dir /cache image --download-db-only
scan() {
  local tag="$1" dir="$2"
  docker image inspect "$tag" --format '{{.Id}}' > "$dir/image-id.txt"
  docker save "$tag" -o "$tmp/image.tar"
  docker run --rm --pull=never "${scanner_user[@]}" -v "$tmp/cache:/cache" -v "$tmp/image.tar:/image.tar:ro" \
    -v "$dir:/scan" "$scanner" --cache-dir /cache image --input /image.tar --skip-db-update \
    --scanners vuln --severity HIGH,CRITICAL --list-all-pkgs --format json --output /scan/vulnerabilities.json --exit-code 0
  python3 scripts/check_image_vulnerabilities.py "$dir/vulnerabilities.json" | tee "$dir/findings.jsonl"
  rm -f "$tmp/image.tar"
}
docker build -t "$default" "./$service"
scan "$default" "$out/default"

docker pull "$source_tag"
resolved="$(docker image inspect "$source_tag" --format '{{index .RepoDigests 0}}')"
[[ "$resolved" =~ ^(python|docker.io/library/python)@sha256:[a-f0-9]{64}$ ]]
printf '%s\n' "$resolved" > "$out/candidate/base.txt"
printf '%s\n' "$source_tag" > "$out/candidate/source-tag.txt"
cp "$service/requirements.txt" "$tmp/context/"
case "$service" in
  drift-engine) cp "$service/server.py" "$service/drift_engine.cpp" "$tmp/context/" ;;
  llm-guard|streamlit-dashboard) cp "$service/app.py" "$tmp/context/" ;;
esac
# Keep failure evidence; a diagnostic completion is never candidate acceptance.
dockerfile=docker/python-alpine-candidate.Dockerfile
if [[ "$service" == streamlit-dashboard ]]; then dockerfile=docker/python-alpine-dashboard-candidate.Dockerfile; fi
if ! docker build -f "$dockerfile" \
  --build-arg "ALPINE_PYTHON_BASE=$resolved" --build-arg "SERVICE=$service" \
  -t "$candidate" "$tmp/context" > "$out/candidate/build.log" 2>&1; then
  cat "$out/candidate/build.log"
  echo build_failed > "$out/candidate/status.txt"
  echo "Candidate rejected for promotion: build failed; inspect the build log."
  exit 0
fi
run=(docker run --rm --pull=never --network none --read-only --cap-drop ALL
     --security-opt no-new-privileges --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777
     --entrypoint python "$candidate")
case "$service" in
  drift-engine) probe='import fastapi, uvicorn, psycopg2, server; import subprocess; result = subprocess.run(["ldd", "/app/drift_engine"], check=True, capture_output=True, text=True); assert "not found" not in result.stdout' ;;
  llm-guard) probe='import fastapi, uvicorn, requests, psycopg2, app' ;;
  streamlit-dashboard) probe='import streamlit, pandas, psycopg2, requests, pyarrow; from importlib.metadata import version; from watchdog.observers import Observer; import tempfile; assert version("watchdog") == "7.1.1"; observer = Observer(); observer.start(); observer.stop(); observer.join(5); assert not observer.is_alive()' ;;
esac
stdlib='import os, ssl, curses, sqlite3, ctypes, readline; from importlib.util import find_spec; assert os.getuid() == 10001; assert all(find_spec(n) is None for n in ("pip", "setuptools", "wheel", "pkg_resources"))'
if "${run[@]}" -c "$stdlib" > "$out/candidate/stdlib.log" 2>&1 &&
   "${run[@]}" -c "$probe" > "$out/candidate/application.log" 2>&1; then
  echo probes_passed > "$out/candidate/status.txt"
else
  echo probes_rejected > "$out/candidate/status.txt"
fi
docker run --rm --network none --entrypoint apk "$candidate" info -v > "$out/candidate/os-packages.txt"
if [[ "$service" == streamlit-dashboard ]]; then
  docker run --rm --network none --entrypoint cat "$candidate" /usr/local/share/watchdog-wheel.sha256 > "$out/candidate/watchdog-wheel.sha256"
fi
scan "$candidate" "$out/candidate"
python3 - <<'PY'
import json
from pathlib import Path
from scripts.check_image_vulnerabilities import findings

root = Path("alpine-comparison")
summary = {}
for profile in ("default", "candidate"):
    report = json.loads((root / profile / "vulnerabilities.json").read_text())
    rows = findings(report)
    summary[profile] = {level: sum(row[0] == level for row in rows) for level in ("HIGH", "CRITICAL")}
summary["candidate_probe_status"] = (root / "candidate/status.txt").read_text().strip()
summary["promotion_authorized"] = False
(root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary))
PY
echo "Diagnostic only: no production runtime changes or release authorization."
