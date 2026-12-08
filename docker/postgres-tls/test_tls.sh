#!/usr/bin/env bash
set -euo pipefail
query() {
    local mode="$1" host="$2" ca="$3" statement="$4"
    docker compose exec -T -e "PGPASSWORD=$INGESTION_DB_PASSWORD" \
        -e "PGSSLMODE=$mode" -e "PGSSLROOTCERT=$ca" -e PGGSSENCMODE=disable postgres \
        psql -X -h "$host" -U sentinel_ingestion -d sentinel -v ON_ERROR_STOP=1 -Atc "$statement"
}
deny_connection() {
    local pattern="$1" output
    shift
    if output="$(query "$@" 'SELECT 1' 2>&1)"; then
        echo "Unexpected database connection success" >&2
        exit 1
    fi
    if ! grep -Eiq "$pattern" <<< "$output"; then
        printf 'Unexpected connection error: %s\n' "$output" >&2
        exit 1
    fi
}
test "$(query verify-full postgres /run/db-ca/ca.crt 'SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()')" = t
deny_connection 'pg_hba.conf rejects|no encryption' disable postgres /run/db-ca/ca.crt
deny_connection 'certificate.*(match|hostname)|does not match' verify-full localhost /run/db-ca/ca.crt
deny_connection 'certificate verify failed|certificate verification failed|self.signed|unable to get local issuer' verify-full postgres /run/db-ca/untrusted.crt
test -z "$(docker port "$(docker compose ps -q postgres)")"
ROLE_TEST_SSLMODE=verify-full ROLE_TEST_HOST=postgres bash docker/roles/test_roles.sh
echo "Verified PostgreSQL TLS and role contract passed"
