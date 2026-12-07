#!/usr/bin/env bash
# A full test run anyone can trust: a fresh, migrated, disposable database for the whole run.
#
# Why this exists: the suite shares one database between every file. Rows left behind by an earlier file are visible to
# the next one, and a migration guard then refuses a downgrade for a reason that has nothing to do with the test being
# run, so the same file passes on its own and fails in the full run (Main, 7 Dec 2026, batch 50 item 18). A fresh
# database per run removes the dirt. The name starts with test_ so the guards that only allow a disposable database
# accept it, and it is dropped at the end.
#
# Usage:
#   scripts/run_full_suite.sh                 # fresh database, full suite, drop the database
#   KEEP=1 scripts/run_full_suite.sh          # keep the database to inspect it afterwards
#   scripts/run_full_suite.sh tests/test_x.py # same, for a subset
#   PYTHON=/path/to/venv/bin/python scripts/run_full_suite.sh   # a virtualenv interpreter
set -euo pipefail

HOST="${PGHOST:-127.0.0.1}"
PORT="${PGPORT:-5432}"
USER="${PGUSER:-postgres}"
PYTHON="${PYTHON:-python3}"  # point this at the interpreter that has the project requirements
NAME="${DB_NAME:-test_full_$(date +%Y%m%d%H%M%S)_$RANDOM}"
URL="postgresql+psycopg://${USER}@${HOST}:${PORT}/${NAME}"
export SESSION_SECRET="${SESSION_SECRET:-test-secret-0123456789abcdef0123456789}"
export APP_ENV="${APP_ENV:-test}"

echo "Creating ${NAME} on ${HOST}:${PORT}"
psql -h "$HOST" -p "$PORT" -U "$USER" -q -c "CREATE DATABASE ${NAME}"

cleanup() {
  if [ "${KEEP:-0}" = "1" ]; then
    echo "Keeping ${NAME} (KEEP=1); DATABASE_URL=${URL}"
    return
  fi
  psql -h "$HOST" -p "$PORT" -U "$USER" -q -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='${NAME}'" >/dev/null 2>&1 || true
  psql -h "$HOST" -p "$PORT" -U "$USER" -q -c "DROP DATABASE IF EXISTS ${NAME}" || true
}
trap cleanup EXIT

echo "Migrating ${NAME} to the alembic head"
DATABASE_URL="$URL" "$PYTHON" -m scripts.initialize_database

echo "Running the suite"
DATABASE_URL="$URL" PYTHONPATH="$(cd "$(dirname "$0")/.." && pwd)" "$PYTHON" -m pytest -q "${@:-tests/}"
