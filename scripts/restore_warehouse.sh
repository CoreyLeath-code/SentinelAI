#!/usr/bin/env bash
# Restore into a NEW isolated database only. Preserve object ACLs.
set -euo pipefail
if [[ $# != 3 || "$3" != --confirm-empty ]]; then
  echo "usage: restore_warehouse.sh TARGET_CONTAINER BACKUP_DIRECTORY --confirm-empty" >&2
  exit 2
fi
target="$1"
backup="$2"
[[ "$target" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]]
for file in warehouse.dump warehouse.sha256 source; do
  test -f "$backup/$file"
  test ! -L "$backup/$file"
done
test "$target" != "$(cat "$backup/source")"
expected="$(cat "$backup/warehouse.sha256")"
[[ "$expected" =~ ^[a-f0-9]{64}$ ]]
actual="$(sha256sum "$backup/warehouse.dump" | cut -d ' ' -f 1)"
if [[ "$actual" != "$expected" ]]; then
  echo "Backup checksum mismatch; refusing restore" >&2
  exit 1
fi
# Validate archive before opening a restore transaction.
docker exec -i "$target" pg_restore --list < "$backup/warehouse.dump" >/dev/null
objects="$(docker exec "$target" psql -X -U sentinel -d sentinel -At -v ON_ERROR_STOP=1 -c "
  SELECT (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public')
       + (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public')
")"
if [[ "$objects" != 0 ]]; then
  echo "Target public schema is not empty; refusing restore" >&2
  exit 1
fi
# Target role names must already exist as NOLOGIN placeholders. ACLs are
# deliberately restored, including PUBLIC revocations on privileged functions.
docker exec -i "$target" pg_restore -U sentinel -d sentinel --no-owner --single-transaction --exit-on-error --no-password < "$backup/warehouse.dump"
echo "Restore complete; keep target isolated until roles and integrity are verified"
