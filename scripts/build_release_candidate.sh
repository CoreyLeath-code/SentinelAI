#!/usr/bin/env bash
# Build and scan the exact image that may later be promoted.
set -euo pipefail
service="${1:?service required}"
case "$service" in ingestion-service|drift-engine|llm-guard|streamlit-dashboard) ;; *) exit 2 ;; esac
source_commit="$(git rev-parse HEAD)"
scanner='aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
mkdir -p release-candidate
docker build --label "org.opencontainers.image.revision=$source_commit" -t "sentinelai-candidate:$service" "./$service"
docker image inspect "sentinelai-candidate:$service" --format '{{.Id}}' > release-candidate/image-id.txt
printf '%s\n' "$source_commit" > release-candidate/source-commit.txt
docker save "sentinelai-candidate:$service" -o release-candidate/image.tar
for attempt in 1 2 3 4; do
  if docker pull "$scanner"; then break; fi
  test "$attempt" -lt 4
  sleep "$((attempt * 5))"
done
docker run --rm --pull=never -v "$PWD/release-candidate:/scan" "$scanner" image --input /scan/image.tar \
  --scanners vuln --severity HIGH,CRITICAL --format json --output /scan/vulnerabilities.json --exit-code 0
docker run --rm --pull=never -v "$PWD/release-candidate:/scan" "$scanner" image --input /scan/image.tar \
  --format cyclonedx --output /scan/sbom.cdx.json
test -s release-candidate/sbom.cdx.json
gzip -n release-candidate/image.tar
(cd release-candidate && sha256sum image.tar.gz image-id.txt source-commit.txt vulnerabilities.json sbom.cdx.json > SHA256SUMS)
if [[ "${RELEASE_ENFORCE:-false}" == true ]]; then
  python3 scripts/check_image_vulnerabilities.py release-candidate/vulnerabilities.json --enforce
else
  python3 scripts/check_image_vulnerabilities.py release-candidate/vulnerabilities.json
fi
