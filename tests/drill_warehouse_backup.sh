#!/usr/bin/env bash
# Dedicated ephemeral CI only; no existing database is modified.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
umask 077
source=sentinel-backup-source-ci
target=sentinel-backup-target-ci
test -z "$(docker ps -aq --filter "name=^/${source}$" --filter "name=^/${target}$")"
work="$(mktemp -d)"
cleanup() {
  local rc=$?
  trap - EXIT
  docker rm -fv "$source" "$target" >/dev/null 2>&1 || true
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
  echo "Database readiness deadline exceeded" >&2
  return 1
}
sql() {
  local name="$1"
  shift
  docker exec -i "$name" psql -X -U sentinel -d sentinel -At -v ON_ERROR_STOP=1 "$@"
}
# Versioned migrations run only at initial source initialization.
start_db "$source" -v "$PWD/docker/initdb:/docker-entrypoint-initdb.d:ro"
for variable in INGESTION_DB_PASSWORD GUARD_DB_PASSWORD DASHBOARD_DB_PASSWORD DRIFT_DB_PASSWORD \
  OUTBOX_WORKER_DB_PASSWORD OUTBOX_OPERATOR_DB_PASSWORD INCIDENT_OPERATOR_DB_PASSWORD \
  INCIDENT_NOTIFICATION_WORKER_PASSWORD INCIDENT_NOTIFICATION_RECEIVER_PASSWORD; do
  export "$variable=$(openssl rand -hex 24)"
done
provision() {
  local name="$1"
  docker exec -i -e INGESTION_DB_PASSWORD -e GUARD_DB_PASSWORD -e DASHBOARD_DB_PASSWORD "$name" \
    psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/roles.sql
  docker exec -i -e DRIFT_DB_PASSWORD "$name" psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/drift.sql
  docker exec -i -e OUTBOX_WORKER_DB_PASSWORD "$name" psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/outbox_worker.sql
  docker exec -i -e OUTBOX_OPERATOR_DB_PASSWORD "$name" psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/outbox_operator.sql
  docker exec -i -e INCIDENT_OPERATOR_DB_PASSWORD "$name" psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/incident_operator.sql
  docker exec -i -e INCIDENT_NOTIFICATION_WORKER_PASSWORD -e INCIDENT_NOTIFICATION_RECEIVER_PASSWORD "$name" \
    psql -X -U sentinel -d sentinel -v ON_ERROR_STOP=1 < docker/roles/incident_notifications.sql
}
provision "$source"
sql "$source" < tests/warehouse_backup_fixture.sql
# Quiescent synthetic workload: capture a deterministic full row inventory.
snapshot() {
  local name="$1"
  sql "$name" <<'SQL'
SELECT format('SELECT %L, count(*), md5(coalesce(string_agg(to_jsonb(t)::text, E''\\n'' ORDER BY to_jsonb(t)::text),'''')) FROM public.%I t;',tablename,tablename)
FROM pg_tables WHERE schemaname='public' ORDER BY tablename
\gexec
SQL
}
snapshot "$source" > "$work/source.snapshot"
backup_started="$(date +%s%N)"
bash scripts/backup_warehouse.sh "$source" "$work/backup"
backup_finished="$(date +%s%N)"
# Show a deliberate post-backup commit is outside the recovery point.
sql "$source" -c "INSERT INTO public.inference_logs(model_id,event_id,payload_sha256) VALUES ('backup-ci','after-backup','fixture')"
start_db "$target"
# Dump ACLs reference cluster-wide roles. Recreate names without logins first.
sql "$target" <<'SQL'
CREATE ROLE sentinel_ingestion NOLOGIN;
CREATE ROLE sentinel_guard NOLOGIN;
CREATE ROLE sentinel_dashboard NOLOGIN;
CREATE ROLE sentinel_drift NOLOGIN;
CREATE ROLE sentinel_outbox_worker NOLOGIN;
CREATE ROLE sentinel_outbox_operator NOLOGIN;
CREATE ROLE sentinel_incident_operator NOLOGIN;
CREATE ROLE sentinel_notification_worker NOLOGIN;
CREATE ROLE sentinel_notification_receiver NOLOGIN;
SQL
cp -a "$work/backup" "$work/corrupt"
printf 'corruption' >> "$work/corrupt/warehouse.dump"
if bash scripts/restore_warehouse.sh "$target" "$work/corrupt" --confirm-empty; then
  echo "Corrupt backup unexpectedly accepted" >&2
  exit 1
fi
restore_started="$(date +%s%N)"
bash scripts/restore_warehouse.sh "$target" "$work/backup" --confirm-empty
restore_finished="$(date +%s%N)"
snapshot "$target" > "$work/target.snapshot"
diff -u "$work/source.snapshot" "$work/target.snapshot"
# Verify restored ACLs BEFORE rotating application roles.
test "$(sql "$target" -c "SELECT has_function_privilege('sentinel_notification_worker','public.receive_incident_notification(bigint)','EXECUTE')")" = f
test "$(sql "$target" -c "SELECT has_function_privilege('sentinel_notification_receiver','public.receive_incident_notification(bigint)','EXECUTE')")" = t
test "$(sql "$target" -c "SELECT has_table_privilege('sentinel_drift','public.incident_notification_outbox','SELECT')")" = f
test "$(sql "$target" -c "SELECT has_function_privilege('sentinel_dashboard','public.claim_incident_notification(uuid)','EXECUTE')")" = f
test "$(sql "$target" -c "SELECT ledger_consistent FROM public.firehose_outbox_health()")" = t
test "$(sql "$target" -c "SELECT ledger_consistent FROM public.incident_notification_health()")" = t
test "$(sql "$target" -c "SELECT count(*) FROM public.inference_logs WHERE event_id='after-backup'")" = 0
test "$(sql "$source" -c "SELECT count(*) FROM public.inference_logs WHERE event_id='after-backup'")" = 1
# A second restore into a populated warehouse is rejected, not overwritten.
if bash scripts/restore_warehouse.sh "$target" "$work/backup" --confirm-empty; then
  echo "Nonempty restore unexpectedly accepted" >&2
  exit 1
fi
provision "$target"
# Prove restored sequence and triggers continue operating, not just row equality.
sql "$target" < tests/warehouse_restore_verify.sql
python3 - "$backup_started" "$backup_finished" "$restore_started" "$restore_finished" "$work/source.snapshot" <<'PY'
import json
import sys
from pathlib import Path

start, end, restore_start, restore_end = map(int, sys.argv[1:5])
print(json.dumps({
    "result": "passed", "snapshot_tables_verified": len(Path(sys.argv[5]).read_text().splitlines()),
    "snapshot_rows_lost": 0, "post_backup_commits_not_restored": 1,
    "backup_seconds": (end - start) / 1e9, "restore_seconds": (restore_end - restore_start) / 1e9,
}), flush=True)
PY
