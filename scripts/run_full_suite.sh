#!/usr/bin/env bash
# A full test run anyone can trust: fresh, migrated, disposable databases, and the leave files on databases named for
# them.
#
# Why this exists: the suite shares one database between every file. Rows left behind by an earlier file are visible to
# the next one, and a migration guard then refuses a downgrade for a reason that has nothing to do with the test being
# run, so the same file passes on its own and fails in the full run (Main, 7 Dec 2026, batch 50 item 18). A fresh
# database per run removes the dirt.
#
# Why there are two databases and not one: two leave files refuse to run on a database that is not named for them.
# app/leave_synthetic_transition.py and app/leave_synthetic_register.py require a name starting with synthetic_leave_
# and synthetic_cycle_, which keeps synthetic data away from a hotel database. Run under one test_full_* name they went
# red for the name alone, and twelve of their assertions passed falsely because they expect ValueError and the guard
# raised one (triage, 9 Dec 2026). So the cycle file runs on synthetic_cycle_*, everything else on synthetic_leave_*,
# exactly as scripts/run_ci_suite.py splits them, and each run prints the database it actually used.
#
# Usage:
#   scripts/run_full_suite.sh                 # both databases, full suite, drop them
#   KEEP=1 scripts/run_full_suite.sh          # keep both databases to inspect them afterwards
#   scripts/run_full_suite.sh tests/test_x.py # same, for a subset
#   PYTHON=/path/to/venv/bin/python scripts/run_full_suite.sh   # a virtualenv interpreter
#   PLAN_ONLY=1 scripts/run_full_suite.sh     # create and migrate both databases, print their URLs, stop; nothing run or dropped
set -euo pipefail

HOST="${PGHOST:-127.0.0.1}"
PORT="${PGPORT:-5432}"
USER="${PGUSER:-postgres}"
PYTHON="${PYTHON:-python3}"  # point this at the interpreter that has the project requirements
STAMP="$(date +%Y%m%d%H%M%S)_$RANDOM"
LEAVE_NAME="${DB_NAME:-synthetic_leave_full_${STAMP}}"
CYCLE_NAME="${CYCLE_DB_NAME:-synthetic_cycle_full_${STAMP}}"
LEAVE_URL="postgresql+psycopg://${USER}@${HOST}:${PORT}/${LEAVE_NAME}"
CYCLE_URL="postgresql+psycopg://${USER}@${HOST}:${PORT}/${CYCLE_NAME}"
export SESSION_SECRET="${SESSION_SECRET:-test-secret-0123456789abcdef0123456789}"
export APP_ENV="${APP_ENV:-test}"

# The guard in app/leave_synthetic_transition.py and app/leave_synthetic_register.py is deliberate and stays as it is:
# the names below are the fix, not a looser check.
case "$LEAVE_NAME" in synthetic_leave_*) ;; *) echo "Refusing: ${LEAVE_NAME} must start with synthetic_leave_" >&2; exit 2;; esac
case "$CYCLE_NAME" in synthetic_cycle_*) ;; *) echo "Refusing: ${CYCLE_NAME} must start with synthetic_cycle_" >&2; exit 2;; esac

CYCLE_FILE="tests/test_return_register_cycle.py"

create_and_migrate() {
  local name="$1" url="$2"
  echo "Creating ${name} on ${HOST}:${PORT}"
  psql -h "$HOST" -p "$PORT" -U "$USER" -q -c "CREATE DATABASE ${name}"
  echo "Migrating ${name} to the alembic head"
  DATABASE_URL="$url" "$PYTHON" -m scripts.initialize_database
}

drop_database() {
  local name="$1"
  psql -h "$HOST" -p "$PORT" -U "$USER" -q -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='${name}'" >/dev/null 2>&1 || true
  psql -h "$HOST" -p "$PORT" -U "$USER" -q -c "DROP DATABASE IF EXISTS ${name}" || true
}

cleanup() {
  if [ "${KEEP:-0}" = "1" ]; then
    echo "Keeping ${LEAVE_NAME} and ${CYCLE_NAME} (KEEP=1)"
    echo "  DATABASE_URL=${LEAVE_URL}"
    echo "  DATABASE_URL=${CYCLE_URL}"
    return
  fi
  drop_database "$CYCLE_NAME"
  drop_database "$LEAVE_NAME"
}
trap cleanup EXIT

create_and_migrate "$LEAVE_NAME" "$LEAVE_URL"
create_and_migrate "$CYCLE_NAME" "$CYCLE_URL"

# PLAN_ONLY=1 creates and migrates the two databases, prints their URLs and stops without running or dropping
# anything. A machine that cannot run the whole suite in one process (a two-minute call limit, say) drives pytest
# itself against these exact databases, so the databases still come from this runner and the proof lines still name
# them. Without it nothing changes.
if [ "${PLAN_ONLY:-0}" = "1" ]; then
  echo "suite-database-plan leave_url=${LEAVE_URL} cycle_url=${CYCLE_URL} leave_database=${LEAVE_NAME} cycle_database=${CYCLE_NAME} cycle_file=${CYCLE_FILE}"
  KEEP=1
  exit 0
fi

echo "Running the suite; ${CYCLE_FILE} runs on ${CYCLE_NAME}, everything else on ${LEAVE_NAME}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# --ignore does not apply to a path named directly on the command line, so the cycle file is also removed from an
# explicit subset; otherwise it would run here, on the leave database, and fail on the guard for the wrong reason.
ARGS=("$@")
[ ${#ARGS[@]} -gt 0 ] || ARGS=(tests/)
MAIN_ARGS=()
for arg in "${ARGS[@]}"; do
  [ "$arg" = "$CYCLE_FILE" ] || MAIN_ARGS+=("$arg")
done
if [ ${#MAIN_ARGS[@]} -eq 0 ]; then
  echo "suite-database-proof database=${LEAVE_NAME} run=main result=skipped:only-the-cycle-file-was-requested"
elif DATABASE_URL="$LEAVE_URL" PYTHONPATH="$ROOT" "$PYTHON" -m pytest -q "${MAIN_ARGS[@]}" --ignore="${CYCLE_FILE}"; then
  echo "suite-database-proof database=${LEAVE_NAME} run=main file=${CYCLE_FILE}:excluded result=passed"
else
  echo "suite-database-proof database=${LEAVE_NAME} run=main file=${CYCLE_FILE}:excluded result=failed"
  exit 1
fi
if DATABASE_URL="$CYCLE_URL" PYTHONPATH="$ROOT" "$PYTHON" -m pytest -q "${CYCLE_FILE}"; then
  echo "suite-database-proof database=${CYCLE_NAME} run=cycle file=${CYCLE_FILE} result=passed"
else
  echo "suite-database-proof database=${CYCLE_NAME} run=cycle file=${CYCLE_FILE} result=failed"
  exit 1
fi
