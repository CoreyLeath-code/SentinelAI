#!/usr/bin/env bash
# Verify the transferred artifact, source identity and loaded image; never rebuild.
set -euo pipefail
service="${1:?service required}"
case "$service" in ingestion-service|drift-engine|llm-guard|streamlit-dashboard) ;; *) exit 2 ;; esac
dir="${2:?candidate directory required}"
source_commit="$(git rev-parse HEAD)"
(cd "$dir" && sha256sum image.tar.gz image-id.txt source-commit.txt vulnerabilities.json sbom.cdx.json | diff - SHA256SUMS)
test "$(cat "$dir/source-commit.txt")" = "$source_commit"
test -s "$dir/sbom.cdx.json"
if [[ "${RELEASE_ENFORCE:-false}" == true ]]; then
  python3 scripts/check_image_vulnerabilities.py "$dir/vulnerabilities.json" --enforce
else
  python3 scripts/check_image_vulnerabilities.py "$dir/vulnerabilities.json"
fi
docker load --input "$dir/image.tar.gz"
image="sentinelai-candidate:$service"
test "$(docker image inspect "$image" --format '{{.Id}}')" = "$(cat "$dir/image-id.txt")"
test "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$source_commit"
echo "Verified scanned image archive and source identity for $service"
