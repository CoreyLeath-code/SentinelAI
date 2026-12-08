#!/bin/sh
set -eu
# Only the server receives its private key; copy to ephemeral storage so
# PostgreSQL's strict ownership and permission checks work with host mounts.
umask 077
test -s /run/db-server/server.crt
test -s /run/db-server/server.key
test -s /run/db-ca/ca.crt
cp /run/db-server/server.crt /run/postgres-tls/server.crt
cp /run/db-server/server.key /run/postgres-tls/server.key
chown postgres:postgres /run/postgres-tls/server.crt /run/postgres-tls/server.key
chmod 0600 /run/postgres-tls/server.crt /run/postgres-tls/server.key
exec /usr/local/bin/docker-entrypoint.sh "$@"
