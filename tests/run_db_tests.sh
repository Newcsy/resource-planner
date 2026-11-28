#!/usr/bin/env bash
# Builds the database on a throwaway local Postgres and checks the permissions.
# Needs Postgres 15 or later installed locally. Usage: tests/run_db_tests.sh
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
bin="$(dirname "$(ls /usr/lib/postgresql/*/bin/initdb | sort -V | tail -1)")"
dir="$(mktemp -d /tmp/planner-pg.XXXXXX)"
port=54329
run() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }
[ "$(id -u)" = 0 ] && chown postgres "$dir"
trap 'run "$bin/pg_ctl" -D "$dir" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$dir"' EXIT

run "$bin/initdb" -D "$dir" -A trust >/dev/null
run "$bin/pg_ctl" -D "$dir" -o "-p $port -c listen_addresses='' -k $dir" -w start >/dev/null
sql() { run "$bin/psql" -h "$dir" -p "$port" -d postgres -v ON_ERROR_STOP=1 -q "$@"; }

sql < "$here/tests/supabase_stub.sql"
sql < "$here/db/schema.sql"
python3 "$here/scripts/planner_json_to_sql.py" "$here/tests/sample_data.json" | sql
sql < "$here/tests/permissions_test.sql"
