#!/usr/bin/env bash
# Only a tag-triggered release job may invoke this after all candidates pass.
set -euo pipefail
service="${1:?service required}"
dir="${2:?candidate directory required}"
case "$service" in
  ingestion-service) name=sentinelai-ingestion ;;
  drift-engine|llm-guard|streamlit-dashboard) name="sentinelai-$service" ;;
  *) exit 2 ;;
esac
test "${GITHUB_REF_TYPE:-}" = tag
tag="${GITHUB_REF_NAME:?tag required}"
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
export RELEASE_ENFORCE=true
bash scripts/verify_release_candidate.sh "$service" "$dir"
repo="ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/$name"
ref="$repo:${tag#v}"
expected="$(cat "$dir/image-id.txt")"
# Do not knowingly overwrite an existing version with a different image.
if docker buildx imagetools inspect "$ref" > "$dir/registry-inspect.txt" 2> "$dir/registry-error.txt"; then
  echo "Version already exists; verifying exact identity before reuse"
else
  if ! grep -Eiq 'manifest unknown|no such manifest|not found' "$dir/registry-error.txt"; then
    echo "Cannot establish absence of registry version" >&2
    exit 1
  fi
  docker tag "sentinelai-candidate:$service" "$ref"
  docker push "$ref"
  docker buildx imagetools inspect "$ref" > "$dir/registry-inspect.txt"
fi
digest="$(awk '$1=="Digest:" {print $2; exit}' "$dir/registry-inspect.txt")"
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
docker pull "$repo@$digest"
test "$(docker image inspect "$repo@$digest" --format '{{.Id}}')" = "$expected"
mkdir -p release-evidence
cp "$dir/sbom.cdx.json" "release-evidence/$service.sbom.cdx.json"
cp "$dir/vulnerabilities.json" "release-evidence/$service.vulnerabilities.json"
python3 - "$service" "$ref" "$repo@$digest" "$dir" <<'PY'
import json
import sys
from pathlib import Path

service, ref, immutable, directory = sys.argv[1:]
candidate = Path(directory)
checksums = dict(line.split(maxsplit=1)[::-1] for line in (candidate / "SHA256SUMS").read_text().splitlines())
evidence = {
    "service": service,
    "version_ref": ref,
    "immutable_ref": immutable,
    "source_commit": (candidate / "source-commit.txt").read_text().strip(),
    "image_id": (candidate / "image-id.txt").read_text().strip(),
    "sha256": checksums,
}
Path(f"release-evidence/{service}.json").write_text(json.dumps(evidence, indent=2) + "\n")
PY
echo "Published and verified $repo@$digest"
