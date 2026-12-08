#!/bin/sh
set -eu
# The one-shot provisioner receives secrets through its environment, not argv.
for password in "$INGESTION_DB_PASSWORD" "$GUARD_DB_PASSWORD" "$DASHBOARD_DB_PASSWORD"; do
    case "$password" in
        *[!0-9a-fA-F]*) echo "Use hexadecimal database service passwords" >&2; exit 1 ;;
    esac
    if [ "${#password}" -lt 32 ]; then
        echo "Database service passwords must contain at least 32 characters" >&2
        exit 1
    fi
done
if [ "$INGESTION_DB_PASSWORD" = "$GUARD_DB_PASSWORD" ] ||
   [ "$INGESTION_DB_PASSWORD" = "$DASHBOARD_DB_PASSWORD" ] ||
   [ "$GUARD_DB_PASSWORD" = "$DASHBOARD_DB_PASSWORD" ] ||
   [ "$INGESTION_DB_PASSWORD" = "$PGPASSWORD" ] ||
   [ "$GUARD_DB_PASSWORD" = "$PGPASSWORD" ] ||
   [ "$DASHBOARD_DB_PASSWORD" = "$PGPASSWORD" ]; then
    echo "Use independent database credentials" >&2
    exit 1
fi
unset password
exec psql -X -q -v ON_ERROR_STOP=1 -f /provision/roles.sql
