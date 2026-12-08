#!/usr/bin/env bash
# Run on a trusted operator host against the dedicated reference warehouse.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then
  echo "usage: backup_warehouse.sh SOURCE_CONTAINER NEW_BACKUP_DIRECTORY" >&2
  exit 2
fi
source_container="$1"
destination="$2"
[[ "$source_container" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]]
# Never overwrite existing backup directories.
mkdir -m 700 -- "$destination"
complete=false
cleanup() {
  if [[ "$complete" != true ]]; then
    echo "Incomplete backup; do not restore from $destination" >&2
    rm -f -- "$destination/warehouse.dump" "$destination/warehouse.sha256" "$destination/source"
  fi
}
trap cleanup EXIT
docker exec "$source_container" pg_dump -U sentinel -d sentinel --format=custom --no-password > "$destination/warehouse.dump"
test -s "$destination/warehouse.dump"
docker exec -i "$source_container" pg_restore --list < "$destination/warehouse.dump" >/dev/null
sha256sum "$destination/warehouse.dump" | cut -d ' ' -f 1 > "$destination/warehouse.sha256"
printf '%s\n' "$source_container" > "$destination/source"
complete=true
echo "Backup complete; protect archive as sensitive warehouse data"
