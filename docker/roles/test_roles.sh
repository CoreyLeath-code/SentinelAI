#!/usr/bin/env bash
set -euo pipefail
sql() {
    local role="$1" password="$2" statement="$3"
    docker compose exec -T -e "PGPASSWORD=$password" \
        -e "PGSSLMODE=${ROLE_TEST_SSLMODE:-prefer}" \
        -e "PGSSLROOTCERT=${ROLE_TEST_SSLROOTCERT:-/run/db-ca/ca.crt}" postgres \
        psql -X -h "${ROLE_TEST_HOST:-127.0.0.1}" -U "$role" -d "${POSTGRES_DB:-sentinel}" -v ON_ERROR_STOP=1 -v VERBOSITY=verbose -Atc "$statement"
}
deny() {
    local output
    if output="$(sql "$@" 2>&1)"; then
        echo "Unexpectedly permitted SQL for $1" >&2
        exit 1
    fi
    if ! grep -q '42501' <<< "$output"; then
        echo "Expected insufficient privilege SQLSTATE for $1" >&2
        printf '%s\n' "$output" >&2
        exit 1
    fi
}
sql sentinel_ingestion "$INGESTION_DB_PASSWORD" "INSERT INTO inference_logs (model_id, status) VALUES ('role-test','ok')"
sql sentinel_guard "$GUARD_DB_PASSWORD" "INSERT INTO incident_summaries (summary,model_used) VALUES ('role-test','stub')"
test "$(sql sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT model_id FROM inference_logs WHERE model_id='role-test'")" = role-test
test "$(sql sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT summary FROM incident_summaries WHERE summary='role-test'")" = role-test
sql sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT i.id, i.type, i.severity, i.resolved, i.created_at, i.model_id, i.model_version, i.feature_name, i.baseline_version, i.detection_count, i.last_window_end, i.last_detected_at, i.acknowledged_at, i.resolved_at, s.summary FROM incidents i LEFT JOIN incident_summaries s ON s.incident_id=i.id"
sql sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT model_id, feature_name, psi, ks_stat, drift_detected, computed_at, model_version, baseline_version, window_start, window_end FROM drift_scores"
deny sentinel_ingestion "$INGESTION_DB_PASSWORD" "SELECT model_id FROM inference_logs"
deny sentinel_ingestion "$INGESTION_DB_PASSWORD" "INSERT INTO incident_summaries (summary) VALUES ('denied')"
deny sentinel_guard "$GUARD_DB_PASSWORD" "INSERT INTO inference_logs (model_id) VALUES ('denied')"
deny sentinel_guard "$GUARD_DB_PASSWORD" "SELECT summary FROM incident_summaries"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SET TRANSACTION READ WRITE; INSERT INTO inference_logs (model_id) VALUES ('denied')"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT features FROM inference_logs"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT details FROM incidents"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT acknowledged_by FROM incidents"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT actor FROM incident_lifecycle_audit"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT public.acknowledge_drift_incident(1)"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT payload_sha256 FROM drift_scores"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT histogram FROM drift_baseline_versions"
deny sentinel_dashboard "$DASHBOARD_DB_PASSWORD" "SELECT event_id FROM drift_incident_events"
deny sentinel_ingestion "$INGESTION_DB_PASSWORD" "CREATE TABLE public.denied (id int)"
deny sentinel_guard "$GUARD_DB_PASSWORD" "CREATE ROLE denied"
echo "Warehouse role contract passed"
