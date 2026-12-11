#!/bin/bash
# Rebuild the gate database `lig_1` from scratch.
#
# The gate database is not reset between runs, and a restore or a test that leaves rows behind (an open service
# period for one employee, for example) makes unrelated tests fail for state, not for code - six files failed that
# way on 11 Dec 2026 and the fix was to rebuild the database, not to touch the tests. Run this before believing a
# group of failures in files you did not change.
#
# Needs the PostgreSQL client tools on PATH (the same install the server uses, so pg_dump matches) and the Python
# that has this project's dependencies. Usage: scripts/rebuild_lig1.sh [database-name]
set -euo pipefail
cd "$(dirname "$0")/.."
DB="${1:-lig_1}"
PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-55432}"
PGUSER="${PGUSER:-postgres}"
export PGHOST PGPORT PGUSER
dropdb --if-exists "$DB"
createdb "$DB"
DATABASE_URL="postgresql+psycopg://${PGUSER}@${PGHOST}:${PGPORT}/${DB}" PYTHONPATH="$PWD" python -m scripts.initialize_database
echo "rebuilt $DB at ${PGHOST}:${PGPORT}"
