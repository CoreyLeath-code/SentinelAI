#!/usr/bin/env bash
# Diagnostic only: never publish or select an alternative image automatically.
set -euo pipefail
service="${1:?service required}"
case "$service" in streamlit-dashboard) ;; *) echo 'Legacy Debian comparison applies only to the dashboard' >&2; exit 2 ;; esac
mkdir -p comparison
scanner='aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
default='python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34'
alternate='python:3.11-slim-trixie'
# Bookworm was already compared and rejected; evaluate a refreshed same-family base.
docker pull "$alternate"
resolved="$(docker image inspect "$alternate" --format '{{index .RepoDigests 0}}')"
[[ "$resolved" =~ ^(python|docker.io/library/python)@sha256:[a-f0-9]{64}$ ]]
printf '%s\n' "$resolved" > comparison/alternate-base.txt
printf '%s\n' "$alternate" > comparison/alternate-source-tag.txt
if [[ "${default##*@}" == "${resolved##*@}" ]]; then
  echo 'Refreshed tag resolves to the already pinned digest; no new base available.' | tee comparison/base-resolution.txt
else
  echo 'Refreshed tag resolves to a different digest; review comparison before promotion.' | tee comparison/base-resolution.txt
fi
docker pull "$scanner"
cache="$(mktemp -d)"
trap 'rm -rf -- "$cache"' EXIT
# Match the runner UID/GID so cache and report files remain runner-owned.
# Explicit writable cache and HOME paths avoid the image default /root directory.
scanner_user=(--user "$(id -u):$(id -g)" --env HOME=/tmp)
# One vulnerability database snapshot for both comparisons.
docker run --rm "${scanner_user[@]}" -v "$cache:/cache" "$scanner" --cache-dir /cache image --download-db-only
for profile in default alternate; do
  base="$default"
  if [[ "$profile" == alternate ]]; then base="$resolved"; fi
  dir="comparison/$profile"
  mkdir -p "$dir"
  printf '%s\n' "$base" > "$dir/base.txt"
  tag="sentinelai-base-comparison:$profile"
  docker build --build-arg "PYTHON_RUNTIME_BASE=$base" -t "$tag" "./$service"
  docker image inspect "$tag" --format '{{.Id}}' > "$dir/image-id.txt"
  docker run --rm --network none --entrypoint sh "$tag" -c 'cat /etc/os-release; python --version; ! command -v pip && ! command -v pip3' > "$dir/runtime.txt"
  docker run --rm --network none --entrypoint python "$tag" -c 'from importlib.util import find_spec; assert all(find_spec(n) is None for n in ("pip", "setuptools", "wheel", "pkg_resources"))' >> "$dir/runtime.txt"
  case "$service" in
    drift-engine)
      docker run --rm --network none --entrypoint python "$tag" -c 'import fastapi, uvicorn, psycopg2, server; import subprocess; subprocess.run(["ldd", "/app/drift_engine"], check=True)' >> "$dir/runtime.txt"
      ;;
    llm-guard)
      docker run --rm --network none --entrypoint python "$tag" -c 'import fastapi, uvicorn, requests, psycopg2, app' >> "$dir/runtime.txt"
      ;;
    streamlit-dashboard)
      docker run --rm --network none --entrypoint python "$tag" -c 'import streamlit, pandas, psycopg2, requests' >> "$dir/runtime.txt"
      ;;
  esac
  docker run --rm --network none --entrypoint dpkg-query "$tag" -W > "$dir/os-packages.txt"
  docker save "$tag" -o "$cache/image.tar"
  docker run --rm --pull=never "${scanner_user[@]}" -v "$cache:/cache" -v "$cache/image.tar:/image.tar:ro" \
    -v "$PWD/$dir:/scan" "$scanner" --cache-dir /cache image --input /image.tar --skip-db-update --scanners vuln \
    --severity HIGH,CRITICAL --list-all-pkgs --format json --output /scan/vulnerabilities.json --exit-code 0
  python3 scripts/check_image_vulnerabilities.py "$dir/vulnerabilities.json" | tee "$dir/findings.jsonl"
  rm -f "$cache/image.tar"
done
python3 - <<'PY'
import json
from pathlib import Path
from scripts.check_image_vulnerabilities import findings

for profile in ("default", "alternate"):
    root = Path("comparison") / profile
    issues = findings(json.loads((root / "vulnerabilities.json").read_text()))
    print(json.dumps({"profile": profile, "base": (root / "base.txt").read_text().strip(),
                      "high": sum(x[0] == "HIGH" for x in issues),
                      "critical": sum(x[0] == "CRITICAL" for x in issues)}))
PY
# Evaluate the sole package whose removal simulation succeeded in PR #176.
# Use the already built local default image; never change a service Dockerfile.
dir="comparison/ncurses-removal"
mkdir -p "$dir"
tag="sentinelai-base-comparison:ncurses-removal"
docker build --network none --pull=false -t "$tag" -f - . <<'DOCKERFILE'
FROM sentinelai-base-comparison:default
USER 0:0
RUN set -eu; \
    apt-get -s remove libncursesw6 > /tmp/removal-plan; \
    test "$(awk '/^Remv / {print $2}' /tmp/removal-plan)" = libncursesw6; \
    apt-get -y --no-auto-remove remove libncursesw6; \
    rm -f /tmp/removal-plan; \
    test "$(dpkg-query -W -f='${db:Status-Status}' libncursesw6 2>/dev/null || true)" != installed
USER 10001:10001
DOCKERFILE
docker image inspect "$tag" --format '{{.Id}}' > "$dir/image-id.txt"
docker run --rm --network none --entrypoint dpkg-query "$tag" -W > "$dir/os-packages.txt"
for profile in default ncurses-removal; do
  docker run --rm --network none --entrypoint dpkg-query "sentinelai-base-comparison:$profile" \
    -W '-f=${binary:Package}\t${Version}\t${db:Status-Status}\n' > "comparison/$profile/installed-status.txt"
done
# Check the actual installed-package delta, not just the solver's predicted removals.
python3 - <<'PY'
from pathlib import Path
def inventory(path):
    rows = (line.split("\t") for line in Path(path).read_text().splitlines())
    return {name: version for name, version, status in rows if status == "installed"}
before = inventory("comparison/default/installed-status.txt")
after = inventory("comparison/ncurses-removal/installed-status.txt")
removed = set(before) - set(after)
assert len(removed) == 1 and next(iter(removed)).split(":")[0] == "libncursesw6", removed
assert all(before.get(name) == version for name, version in after.items())
PY
# A broken standard-library module is evidence against promotion, not a reason to hide it.
if docker run --rm --network none --entrypoint python "$tag" -c 'import curses, sqlite3, ssl, ctypes' > "$dir/stdlib-probe.txt" 2>&1; then
  echo passed > "$dir/stdlib-status.txt"
else
  echo rejected > "$dir/stdlib-status.txt"
fi
case "$service" in
  drift-engine) probe='import fastapi, uvicorn, psycopg2, server; import subprocess; result = subprocess.run(["ldd", "/app/drift_engine"], check=True, capture_output=True, text=True); assert "not found" not in result.stdout' ;;
  llm-guard) probe='import fastapi, uvicorn, requests, psycopg2, app' ;;
  streamlit-dashboard) probe='import streamlit, pandas, psycopg2, requests' ;;
esac
if docker run --rm --network none --entrypoint python "$tag" -c "$probe" > "$dir/application-probe.txt" 2>&1; then
  echo passed > "$dir/application-status.txt"
else
  echo rejected > "$dir/application-status.txt"
fi
docker save "$tag" -o "$cache/image.tar"
docker run --rm --pull=never "${scanner_user[@]}" -v "$cache:/cache" -v "$cache/image.tar:/image.tar:ro" \
  -v "$PWD/$dir:/scan" "$scanner" --cache-dir /cache image --input /image.tar --skip-db-update --scanners vuln \
  --severity HIGH,CRITICAL --list-all-pkgs --format json --output /scan/vulnerabilities.json --exit-code 0
python3 scripts/check_image_vulnerabilities.py "$dir/vulnerabilities.json" | tee "$dir/findings.jsonl"
rm -f "$cache/image.tar"
echo "Candidate stdlib: $(cat "$dir/stdlib-status.txt"); application: $(cat "$dir/application-status.txt")"

echo "Diagnostic comparison only; retain the existing pinned release base until review."
