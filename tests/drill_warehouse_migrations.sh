#!/usr/bin/env bash
# Disposable GitHub-hosted runner only.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
umask 077
managed=sentinel-migration-managed-ci
legacy=sentinel-migration-legacy-ci
test -z "$(docker ps -aq --filter "name=^/${managed}$" --filter "name=^/${legacy}$")"
work="$(mktemp -d)"
cleanup() {
  local rc=$?
  trap - EXIT
  docker rm -fv "$managed" "$legacy" >/dev/null 2>&1 || true
  rm -rf "$work"
  exit "$rc"
}
trap cleanup EXIT
start_db() {
  local name="$1"
  shift
  docker run -d --name "$name" --network none -e POSTGRES_USER=sentinel \
    -e POSTGRES_DB=sentinel -e POSTGRES_PASSWORD="$(openssl rand -hex 32)" "$@" postgres:16-alpine >/dev/null
  for attempt in $(seq 1 60); do
    if docker exec "$name" pg_isready -h 127.0.0.1 -U sentinel -d sentinel >/dev/null; then return; fi
    sleep 2
  done
  return 1
}
sql() {
  docker exec "$managed" psql -X -U sentinel -d sentinel -At -v ON_ERROR_STOP=1 -c "$1"
}
run() {
  python3 scripts/migrate_warehouse.py "$@"
}
reject() {
  local expected="$1"
  shift
  if run "$@" > "$work/rejected.log" 2>&1; then
    echo "Unexpected migration success" >&2
    exit 1
  fi
  grep -F "$expected" "$work/rejected.log"
}
start_db "$managed"
mkdir "$work/prefix" "$work/changed" "$work/next"
cp docker/initdb/0[1-9]_*.sql docker/initdb/1[0-2]_*.sql "$work/prefix/"
run "$managed" --apply --directory "$work/prefix"
test "$(sql 'SELECT count(*) FROM sentinel_migrations.applied')" = 12
sql "INSERT INTO public.inference_logs(model_id,event_id,payload_sha256) VALUES ('migration-ci','migration-fixture','fixture')"
reject "pending migrations" "$managed" --verify
run "$managed" --apply
run "$managed" --verify
test "$(sql 'SELECT count(*) FROM sentinel_migrations.applied')" = 13
test "$(sql "SELECT count(*) FROM public.inference_logs WHERE event_id='migration-fixture'")" = 1
ledger_before="$(sql "SELECT md5(string_agg(to_jsonb(a)::text, ',' ORDER BY version)) FROM sentinel_migrations.applied a")"
run "$managed" --apply
test "$(sql "SELECT md5(string_agg(to_jsonb(a)::text, ',' ORDER BY version)) FROM sentinel_migrations.applied a")" = "$ledger_before"
cp docker/initdb/*.sql "$work/changed/"
printf '\n-- deliberate checksum change\n' >> "$work/changed/01_schema.sql"
reject "migration history checksum" "$managed" --apply --directory "$work/changed"
reject "migration history checksum" "$managed" --apply --directory "$work/prefix"
cp docker/initdb/*.sql "$work/next/"
cat > "$work/next/14_ci_probe.sql" <<'SQL'
BEGIN;
CREATE TABLE public.migration_ci_probe(id integer PRIMARY KEY);
INSERT INTO public.migration_ci_probe VALUES (1);
SELECT 1/0;
COMMIT;
SQL
reject "division by zero" "$managed" --apply --directory "$work/next"
test "$(sql "SELECT to_regclass('public.migration_ci_probe') IS NULL")" = t
test "$(sql 'SELECT count(*) FROM sentinel_migrations.applied')" = 13
cat > "$work/next/14_ci_probe.sql" <<'SQL'
BEGIN;
CREATE TABLE public.migration_ci_probe(id integer PRIMARY KEY);
INSERT INTO public.migration_ci_probe VALUES (1);
COMMIT;
SQL
# Two competing upgrades must converge on one execution and one ledger row.
run "$managed" --apply --directory "$work/next" > "$work/first.log" 2>&1 &
first=$!
run "$managed" --apply --directory "$work/next" > "$work/second.log" 2>&1 &
second=$!
wait "$first" || { cat "$work/first.log"; exit 1; }
wait "$second" || { cat "$work/second.log"; exit 1; }
run "$managed" --verify --directory "$work/next"
test "$(sql 'SELECT count(*) FROM sentinel_migrations.applied')" = 14
test "$(sql 'SELECT count(*) FROM public.migration_ci_probe')" = 1
sql 'CREATE ROLE migration_ci_unprivileged NOLOGIN'
test "$(sql "SELECT has_schema_privilege('migration_ci_unprivileged','sentinel_migrations','USAGE')")" = f
test "$(sql "SELECT has_table_privilege('migration_ci_unprivileged','sentinel_migrations.applied','SELECT')")" = f
start_db "$legacy" -v "$PWD/docker/initdb:/docker-entrypoint-initdb.d:ro"
reject "untracked or partially initialized warehouse" "$legacy" --apply
test "$(docker exec "$legacy" psql -X -U sentinel -d sentinel -At -c "SELECT to_regnamespace('sentinel_migrations') IS NULL")" = t
echo '{"result":"passed","historical_migrations":13,"synthetic_upgrade":14,"concurrent_applies":2,"checksum_rejection":true,"rollback_atomic":true,"legacy_rejection":true,"ledger_private":true}'
