"""Owner-operated migration runner for a new or previously tracked warehouse."""
import argparse
import hashlib
import re
import subprocess
from pathlib import Path

DEFAULT_DIRECTORY = Path(__file__).resolve().parents[1] / "docker" / "initdb"


def migrations(directory):
    result = []
    for path in sorted(directory.glob("*.sql")):
        match = re.fullmatch(r"([0-9]{2,})_[a-z0-9_]+\.sql", path.name)
        if not match or path.is_symlink():
            raise ValueError("unexpected migration file: " + path.name)
        raw = path.read_bytes()
        version = int(match.group(1))
        body = raw.decode("utf-8")
        # Historical migrations 002 onward own an outer BEGIN/COMMIT.
        # Remove only those exact, standalone boundary statements so the
        # runner can commit DDL and its ledger atomically in one transaction.
        if version != 1:
            begin = re.search(r"(?m)^BEGIN;[ \t]*$", body)
            end = re.search(r"(?m)^COMMIT;[ \t]*\n?\Z", body)
            if not begin or not end or begin.end() >= end.start():
                raise ValueError("missing outer transaction: " + path.name)
            if any(line.strip() and not line.lstrip().startswith("--")
                   for line in body[:begin.start()].splitlines()):
                raise ValueError("unexpected SQL before BEGIN: " + path.name)
            body = body[begin.end():end.start()]
        if re.search(r"(?mi)^\s*(?:BEGIN|COMMIT|ROLLBACK|END|ABORT|START TRANSACTION|PREPARE TRANSACTION)\s*;", body):
            raise ValueError("additional transaction boundary: " + path.name)
        if re.search(r"(?m)^\s*\\", body):
            raise ValueError("psql metacommand not supported: " + path.name)
        result.append((version, path.name, hashlib.sha256(raw).hexdigest(), body))
    result.sort(key=lambda item: item[0])
    if not result or [item[0] for item in result] != list(range(1, len(result) + 1)):
        raise ValueError("migration versions must be a contiguous unique sequence starting at 1")
    return result


def plan(items, verify=False):
    values = ",\n".join(f"({v},'{name}','{digest}')" for v, name, digest, _ in items)
    script = [r"""\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='120s';
SET LOCAL search_path=public,pg_catalog;
SELECT pg_catalog.pg_advisory_xact_lock(71354002);
DO $guard$
BEGIN
    IF pg_catalog.to_regclass('sentinel_migrations.applied') IS NULL THEN
        IF EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname='sentinel_migrations') OR
           EXISTS (SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public') OR
           EXISTS (SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public') OR
           EXISTS (SELECT 1 FROM pg_catalog.pg_type t JOIN pg_catalog.pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public') THEN
            RAISE EXCEPTION 'untracked or partially initialized warehouse: manual reconciliation required';
        END IF;
    END IF;
END
$guard$;
CREATE SCHEMA IF NOT EXISTS sentinel_migrations;
REVOKE ALL ON SCHEMA sentinel_migrations FROM PUBLIC;
CREATE TABLE IF NOT EXISTS sentinel_migrations.applied (
    version integer PRIMARY KEY CHECK(version>0),
    filename text NOT NULL UNIQUE,
    sha256 text NOT NULL CHECK(sha256 ~ '^[0-9a-f]{64}$'),
    applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
REVOKE ALL ON sentinel_migrations.applied FROM PUBLIC;
CREATE TEMP TABLE expected_migrations(version integer PRIMARY KEY,filename text NOT NULL,sha256 text NOT NULL) ON COMMIT DROP;
""", "INSERT INTO expected_migrations VALUES\n" + values + ";", """
DO $check$
BEGIN
    IF EXISTS (
        SELECT 1 FROM sentinel_migrations.applied a
        LEFT JOIN expected_migrations e USING(version)
        WHERE e.version IS NULL OR a.filename<>e.filename OR a.sha256<>e.sha256
    ) THEN RAISE EXCEPTION 'migration history checksum, filename or version mismatch'; END IF;
    IF (SELECT count(*) FROM sentinel_migrations.applied) <>
       (SELECT coalesce(max(version),0) FROM sentinel_migrations.applied) THEN
        RAISE EXCEPTION 'migration history is not a contiguous prefix';
    END IF;
END
$check$;
"""]
    if verify:
        script.append("""
DO $verify$
BEGIN
    IF (SELECT count(*) FROM sentinel_migrations.applied) <>
       (SELECT count(*) FROM expected_migrations) THEN
        RAISE EXCEPTION 'pending migrations';
    END IF;
END
$verify$;
ROLLBACK;
""")
    else:
        for version, name, digest, body in items:
            script.append(f"""SELECT NOT EXISTS(SELECT 1 FROM sentinel_migrations.applied WHERE version={version}) AS pending \\gset
\\if :pending
\\echo Applying {name}
{body}
INSERT INTO sentinel_migrations.applied(version,filename,sha256) VALUES ({version},'{name}','{digest}');
\\endif
""")
        script.append("COMMIT;")
    return "\n".join(script) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container")
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIRECTORY,
                        help="trusted, reviewed migration source directory")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.container):
        parser.error("invalid container name")
    items = migrations(args.directory)
    subprocess.run(
        ["docker", "exec", "-i", args.container, "psql", "-X", "-U", "sentinel",
         "-d", "sentinel", "-v", "ON_ERROR_STOP=1"],
        input=plan(items, verify=args.verify), text=True, check=True, timeout=600,
    )
    print(f"Migration history verified: {len(items)} versions", flush=True)


if __name__ == "__main__":
    main()
