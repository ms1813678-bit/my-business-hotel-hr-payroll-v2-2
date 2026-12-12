#!/bin/bash
# Seven checks that must pass before a push, because each of them has failed after one.
#
# 1. Every tracked tests/test_*.py has a measured weight in scripts/ci_linux_seconds.json. The Linux plan refuses to
#    distribute an unweighted file and the run dies in planning, so a missing weight means the push tests nothing.
# 2. ruff on the Python files this branch changes, counting only the errors this branch adds. A lint error is cheaper to
#    find here than in a ninety-minute run, and several of those files carry debt from before the branch, so the check
#    compares each file at the base with the same file now instead of asking whether the file is clean.
# 3. The four i18n gates and the migration step. An uncatalogued screen sentence kills the run in planning; the
#    backend audit covers the refusal and action wording the screen audit does not read; the runtime gate renders the
#    GET routes and catches a page that shows the wrong language; and initialize_database is the only thing that runs
#    every migration, which CI does on a fresh database and this checkout never does otherwise. All four failed in CI
#    while this script passed on 11 Dec 2026, so each one runs here and any failure is a failure of the script.
# 5. The source pins. Two Windows jobs died in one push on 10 Dec 2026 because a pinned file changed and its pin did
#    not: the product pin for `app/attendance_import.py` and the test-candidate hash in `windows-parser-candidate.yml`.
#    A pin that nothing reads until CI reads it is a promise, so this reads it here.
#
# Usage: scripts/pre_push_check.sh [base-ref]        base-ref defaults to origin/ui-overhaul
#        scripts/pre_push_check.sh --base <ref>     the same base, named explicitly. This is how the gate is run
#                                                   over a whole branch on the bytes a fresh clone checked out:
#                                                   --base $(git merge-base HEAD origin/main)
#        RUFF=/path/to/ruff to pick a specific ruff binary (default: ruff on PATH)
set -u
cd "$(dirname "$0")/.." || exit 1

# What this run actually covered. A gate that passes while covering nothing is the failure this script keeps meeting:
# a grep that used one pattern, a 2>/dev/null on the diff that feeds it, a step that prints a note when its server is
# missing. Zero coverage is therefore a failure here, not a quiet pass, and the last lines print the counts.
files_checked=0
tests_run=0
gates_run=0

# An early refusal ends the run the same way the last line does: a verdict and the exit code in the file. Without that,
# a detached run that refused at the diff left no exit file and read as still running (11 Dec 2026).
fail_now() {
  echo "GATE RESULT: FAIL (${files_checked} files, ${tests_run} tests, ${gates_run} gates)"
  printf '%s\n' 1 > "${PREPUSH_RESULT_FILE:-/tmp/prepush_gate.exit}"
  exit 1
}

coverage_summary() {
  echo "coverage: ${files_checked} file(s) inspected, ${tests_run} test(s) run, ${gates_run} gate(s) run"
  if [ "$tests_run" -eq 0 ] || [ "$gates_run" -eq 0 ]; then
    echo "FAIL: this run covered nothing (${tests_run} tests, ${gates_run} gates), so passing means nothing"
    exit 1
  fi
}

# `--coverage-selftest` proves the zero-coverage failure fires without needing a database or a suite, so CI can run it
# on every push. It is the one thing this script cannot demonstrate about itself: that passing means it looked.
coverage_selftest=0
base=""
explicit_base=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --coverage-selftest) coverage_selftest=1; shift ;;
    --base)
      # An explicit base is how the gate runs over a whole branch, on the bytes a clone checked out, instead of over one
      # push's delta. It is never guessed from a branch name: the caller names the commit.
      if [ -z "${2:-}" ]; then
        echo "FAIL: --base needs a commit, e.g. --base \$(git merge-base HEAD origin/main)"
        fail_now
      fi
      base="$2"; explicit_base=1; shift 2 ;;
    --base=*)
      base="${1#--base=}"; explicit_base=1; shift ;;
    --*)
      echo "FAIL: unknown option '$1'"
      fail_now ;;
    *)
      if [ -n "$base" ]; then
        echo "FAIL: two bases named ('$base' and '$1'); name one"
        fail_now
      fi
      base="$1"; shift ;;
  esac
done

if [ "$coverage_selftest" -eq 1 ]; then
  coverage_summary
  echo "FAIL: the zero-coverage guard did not fire"
  exit 1
fi

base="${base:-origin/ui-overhaul}"
# A base that does not resolve makes every git diff below return nothing, and an empty diff is read as "nothing
# changed": the derived test list and the ruff delta then pass without looking at anything. Fail loudly instead.
if ! git rev-parse --verify --quiet "$base^{commit}" >/dev/null; then
  echo "FAIL: base '$base' is not a commit in this repository, so nothing below can be derived from it"
  fail_now
fi
status=0
# Every step says when it started and what it took, so a gate that got slower names the step that got slower.
t0=$(date +%s)
mark() { echo "  [$(( $(date +%s) - t0 ))s] $*"; }
if [ -z "$(git diff --name-only "$base"...HEAD)" ]; then
  if [ "$explicit_base" -eq 1 ]; then
    # An explicit base is used to run the whole branch on the pushed bytes. An empty diff there does not mean there is
    # nothing to check: it means the base is wrong (the wrong commit, or a shallow clone that cannot reach it), and a
    # gate that passed here would have proved nothing about the bytes it was asked to check.
    echo "FAIL: --base '$base' was named explicitly and nothing differs from it, so this run would check nothing."
    echo "      Name the branch point instead, e.g. --base \$(git merge-base HEAD origin/main)."
  else
    echo "FAIL: nothing differs between '$base' and HEAD, so there is nothing for this gate to check"
  fi
  fail_now
fi

mark "step 0: module check"
# 0. Every app module an import names exists, unless the import is guarded. A missing file broke the pushed branch on
#    11 Dec 2026 while the working tree stayed green, so this runs before anything that can pass for the wrong reason.
if ! python3 scripts/check_missing_modules.py; then
  echo "FAIL: an import names a module that is not in the repository"
  status=1
fi

mark "step 1: weights"
missing=$(python3 - "$base" <<'PY'
import json, subprocess, sys
from pathlib import Path

base = sys.argv[1]
weights = json.loads(Path("scripts/ci_linux_seconds.json").read_text(encoding="utf-8"))["seconds"]
# The cycle file is driven by the same plan in its own pass and carries no weight, exactly as the guard test reads it.
sys.path.insert(0, ".")
from scripts.run_ci_suite import CYCLE_FILES

tracked = subprocess.run(["git", "ls-files", "tests/test_*.py"], capture_output=True, text=True, check=True).stdout.split()
unweighted = sorted(name for name in tracked if name not in weights and name not in CYCLE_FILES)
for name in unweighted:
    print(name)
sys.exit(1 if unweighted else 0)
PY
) || status=1
if [ -n "$missing" ]; then
  echo "FAIL: these test files have no measured weight, so the Linux plan will refuse to run:"
  printf '  %s\n' $missing
  echo "  measure each one and add its seconds to scripts/ci_linux_seconds.json"
fi

mark "step 2: derived test list"
# 3. The test files that read the reason table or the comparator's wording. The reason table changed and a file that
#    reads it was pushed without being run (11 Dec 2026), so the list is derived from the imports, never remembered.
#    It also picks up the tests that name a template or a route this branch changed: a screen whose sentence moved is
#    exactly what a reason-table-only list missed on 11 Dec 2026.
# A template is named by its stem in the tests, not by its file name: security_roster.html is reached through
# /security-roster/preview. Each touched name is searched three ways - as written, without .html, and with dashes -
# or a screen's own tests stay out of the run (security_roster.html cost a red head on 11 Dec 2026).
touched=()
while IFS= read -r t; do
  [ -n "$t" ] || continue
  touched+=("$t")
  case "$t" in
    *.html)
      stem=${t%.html}
      # Only a two-word stem is searched bare: 'employees' or 'security' alone matches half the suite, and a list
      # that selects everything selects nothing.
      # The dashed stem is how a page is reached in a test (/security-roster/preview); the underscored stem alone
      # matches half the suite through unrelated identifiers, so it is not used.
      case "$stem" in
        *_*) touched+=("$(printf '%s' "$stem" | tr '_' '-')") ;;
      esac ;;
    *.py) touched+=("${t%.py}") ;;
  esac
done < <(git diff --name-only "$base"...HEAD | grep -E '^(app/templates/|app/.*_routes\.py)' | sed 's#^app/templates/##; s#^app/##')
reason_tests=()
while IFS= read -r file; do reason_tests+=("$file"); done < <(
  { grep -lE "attendance_reasons|threeway_text" tests/test_*.py
    if [ "${#touched[@]}" -gt 0 ]; then
      # -f, not repeated -e: grep takes exactly one argument after -e, so every later name became a file name and the
      # whole derivation silently used one pattern until 11 Dec 2026. A pattern file cannot fail that way.
      grep -lF -f <(printf '%s\n' "${touched[@]}") tests/test_*.py
    fi
  } | sort -u)
# Two holes the derivation above cannot see, both measured on 11 Dec 2026.
# (a) A test file this branch changed or added is always run. The patterns read app code, and a new test that imports
#     `from app import main` matched nothing, so its own five tests would have been pushed unrun.
# (b) app/main.py holds the central exception handlers that answer every route, and the touched-pattern reads only
#     templates and *_routes.py, so a change to a handler derived no route test at all. The handler names are a named
#     set, not every test that imports app.main: that would be 154 files, and the gate would become the full suite.
while IFS= read -r extra; do [ -n "$extra" ] && reason_tests+=("$extra"); done < <(
  { git diff --name-only "$base"...HEAD | grep -E '^tests/test_[^/]*\.py$'
    if git diff --name-only "$base"...HEAD | grep -qx 'app/main.py'; then
      grep -lE "database_unavailable_handler|unexpected_exception_handler|_friendly_error_page|database_down|busy_response|authentication_exception_handler" tests/test_*.py
    fi
  })
# (c) The guards that read the whole tree. A changed path cannot derive them - every branch can break them - and all
#     three answer a red that CI found after a green gate on 11 Dec 2026: the relay-phrasing scan (a phrase came back in
#     a product file), the error-code guard (four codes had a branch and no sender), and the keyword scan (a parameter
#     came off a function and five call sites kept passing it, so 26 tests raised TypeError). They run on every gate.
for whole_tree in tests/test_no_relay_phrasing_in_the_repo.py tests/test_error_code_guard.py \
                tests/test_no_unknown_keywords.py; do
  [ -f "$whole_tree" ] && reason_tests+=("$whole_tree")
done
# (d) The test files that use a symbol this branch changed. The derivation above reads templates and route modules,
#     so a plain module slipped through: app/audit_values.py changed its audit text from `Chef` to `position=Chef` and a
#     test asserting the old shape was pushed unrun, with CI finding it (12 Dec 2026). This reads the diff, maps every
#     changed line to its enclosing function or class, and selects the test files that name it or import its module. A
#     name that matches most of the suite is skipped and printed: a list that selects everything selects nothing.
mark "step 2d: tests that use a changed symbol"
affected_log=$(mktemp)
if ! python3 scripts/affected_tests.py "$base" >"$affected_log" 2>"$affected_log.why"; then
  echo "FAIL: the changed-symbol derivation itself failed, so its list cannot be trusted"
  status=1
fi
while IFS= read -r affected; do
  [ -n "$affected" ] && [ -f "tests/$affected" ] && reason_tests+=("tests/$affected")
done <"$affected_log"
echo "affected by changed symbols: $(grep -c . "$affected_log" || true) file(s)"
sed 's/^/  /' "$affected_log.why" | head -20
rm -f "$affected_log" "$affected_log.why"

reason_tests=($(printf '%s\n' "${reason_tests[@]}" | sed '/^$/d' | sort -u))

if [ "${#reason_tests[@]}" -eq 0 ]; then
  echo "FAIL: the derived test list is empty - the rule or its patterns are wrong, and an empty list runs nothing"
  fail_now
fi
echo "derived test files: ${#reason_tests[@]}"
reason_log=$(mktemp)
# One pytest process per chunk of files. The whole list in one process needs more memory than this machine has: the
# 198-file list was killed by the OOM killer at 1.48 GB with the run at 98%, and a killed run prints no result line, so
# the gate read like one that did nothing (12 Dec 2026). Same files, same coverage, a fresh process per chunk.
reason_chunk=40
reason_failed=0
reason_chunks=0
for ((reason_i = 0; reason_i < ${#reason_tests[@]}; reason_i += reason_chunk)); do
  reason_chunks=$((reason_chunks + 1))
  reason_slice=("${reason_tests[@]:reason_i:reason_chunk}")
  echo "  chunk ${reason_chunks}: ${#reason_slice[@]} file(s)" >>"$reason_log"
  if ! DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/postgres}" \
       SESSION_SECRET="${SESSION_SECRET:-x0123456789abcdef0123456789abcdef}" APP_ENV=test \
       PYTHONPATH="$(pwd)" "${PYTHON:-python3}" -m pytest -q "${reason_slice[@]}" >>"$reason_log" 2>&1; then
    reason_failed=1
  fi
done
if [ "$reason_failed" -ne 0 ]; then
  echo "FAIL: a test file that reads the reason table did not pass. Its own output follows:"
  sed 's/^/  /' "$reason_log"
  # Some of these failures do not reproduce. Before rerunning anything, read docs/known-flakes.md and save this run's
  # log: a rerun destroys the only evidence there is.
  echo "  (if this failure does not reproduce, save this log under docs/gate-failures/ and add it to docs/known-flakes.md)"
  status=1
fi
reason_count() {
  grep -oE "[0-9]+ $1" "$reason_log" | grep -oE '^[0-9]+' | awk '{s += $1} END {print s + 0}'
}
reason_passed=$(reason_count passed)
reason_failed_n=$(reason_count failed)
reason_skipped=$(reason_count skipped)
# The count that matters is what PASSED beside what was COLLECTED: one test failing makes the first one lower while the
# collection is unchanged, and a failure must never be read as a test that disappeared (12 Dec 2026).
reason_collected=$((reason_passed + reason_failed_n + reason_skipped))
if [ "$reason_collected" -eq 0 ]; then
  echo "reason-table tests: no result line"
else
  echo "reason-table tests: ${reason_passed} passed, ${reason_failed_n} failed, ${reason_skipped} skipped in ${reason_chunks} chunk(s)"
fi
echo "reason-table collected: ${reason_collected} (collected = passed + failed + skipped; this is what the list holds)"
tests_run=$((tests_run + reason_passed))
files_checked=$((files_checked + ${#reason_tests[@]}))
rm -f "$reason_log"

mark "step 2b: collection is stable"
# Collecting the same list twice on the same tree must give the same tests. A `skipif` that reads a file, a port, a
# database or an environment variable makes a test vanish on some runs, and a suite that quietly shrinks still shows
# green - worse than a red run, because nothing tells you what stopped being tested (12 Dec 2026).
collect_log=$(mktemp)
collect_two=$(mktemp)
if ! DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/postgres}" \
     SESSION_SECRET="${SESSION_SECRET:-x0123456789abcdef0123456789abcdef}" APP_ENV=test \
     PYTHONPATH="$(pwd)" "${PYTHON:-python3}" -m pytest --collect-only -q "${reason_tests[@]}" >"$collect_log" 2>&1; then
  echo "FAIL: the test list cannot even be collected. Its own output follows:"
  sed 's/^/  /' "$collect_log"
  status=1
else
  DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/postgres}" \
    SESSION_SECRET="${SESSION_SECRET:-x0123456789abcdef0123456789abcdef}" APP_ENV=test \
    PYTHONPATH="$(pwd)" "${PYTHON:-python3}" -m pytest --collect-only -q "${reason_tests[@]}" >"$collect_two" 2>&1 || true
  if ! diff <(grep -a '::' "$collect_log" | sort) <(grep -a '::' "$collect_two" | sort) >"$collect_log.diff" 2>&1; then
    echo "FAIL: the collected tests are not the same between two collections on the same tree:"
    sed 's/^/  /' "$collect_log.diff" | head -40
    echo "  (a collection that depends on state means some runs silently test less: find the skipif or the import"
    echo "   condition that reads a file, a port, a database or an environment variable)"
    status=1
  else
    echo "collection stable: $(grep -ac '::' "$collect_log") tests, twice"
  fi
  rm -f "$collect_log.diff"
fi
rm -f "$collect_log" "$collect_two"

mark "step 3: i18n gates"
# 4. The i18n gates. A screen sentence with no English or Chinese entry stops the run before a single test, and this is
#    the third time today. If the gate cannot run at all - wrong interpreter, missing settings - that is a failure, not
#    a pass: a check that stays silent about what it could not read is worse than no check.
for gate in "scripts/i18n_audit.py --check" "scripts/i18n_backend_audit.py --check" \
            "scripts/i18n_runtime_gate.py --check" "scripts/i18n_catalog_drift.py --check" \
            "-m scripts.initialize_database"; do
  gate_log=$(mktemp)
  # shellcheck disable=SC2086
  if ! DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:55432/postgres}" \
       SESSION_SECRET="${SESSION_SECRET:-x0123456789abcdef0123456789abcdef}" APP_ENV=test \
       PYTHONPATH="$(pwd)" "${PYTHON:-python3}" $gate >"$gate_log" 2>&1; then
    echo "FAIL: '$gate' did not pass, or did not run at all. Its own output follows:"
    sed 's/^/  /' "$gate_log"
    echo "  (if this says the program cannot start, the interpreter or the settings are wrong: fix that, do not skip)"
    status=1
  fi
  gates_run=$((gates_run + 1))
  rm -f "$gate_log"
done

mark "step 4: ruff delta"
changed=$(git diff --name-only "$base"...HEAD -- '*.py')
changed_count=$(printf '%s\n' $changed | grep -c . || true)
echo "ruff delta: ${changed_count:-0} Python file(s) in this diff"
if [ -n "$changed" ]; then
  files_checked=$((files_checked + changed_count))
  if ! ruff_added=$("${PYTHON:-python3}" scripts/pre_push_ruff_delta.py "$base" $changed); then
    echo "FAIL: ruff reports errors this branch adds:"
    printf '%s\n' "$ruff_added" | sed 's/^/  /'
    status=1
  fi
fi

mark "step 5: source pins"
# 4. The source pins: every file this batch changes that a manifest under verification/ or a workflow pins with a
#    literal hash has to match its pin. Refreshed with `scripts/check_pins.py --write`; the pins are generated, not
#    typed, and this is the check that says so.
pins_log=$(mktemp)
if ! "${PYTHON:-python3}" scripts/check_pins.py --check "$base" >"$pins_log" 2>&1; then
  echo "FAIL: a pinned file changed without its pin, or a pin cannot be read. Its own output follows:"
  sed 's/^/  /' "$pins_log"
  echo "  (refresh with: ${PYTHON:-python3} scripts/check_pins.py --write $base)"
  status=1
fi
rm -f "$pins_log"

# 5. The PostgreSQL acceptance list. The ordinary suite runs on SQLite, where the restore gate is a no-op on both
#    sides, so a route can answer 500 on PostgreSQL while every test that touches it is green. That is how the
#    clearance 500 reached a pushed head (10 Dec 2026) and how the fingerprint decode sentence changed when lxml became
#    a test dependency with nothing local noticing (11 Dec 2026). The list is scripts/prepush_pg_tests.txt; every run
#    creates its own database from HOTEL_PREPUSH_PG_URL and drops it again. The variable is required: a run without a
#    server fails instead of printing a note, because a check that quietly does nothing is worse than no check.
mark "step 6: postgres acceptance"
if [ -z "${HOTEL_PREPUSH_PG_URL:-}" ]; then
  # No opt-out: a step that prints a note and passes when its server is missing is the kind that let the clearance 500
  # and the fingerprint decode sentence reach a pushed head. Every run prints "postgresql acceptance: N passed" or fails.
  echo "FAIL: no PostgreSQL server was named, so the acceptance list could not run. Name a disposable server, e.g."
  echo "      HOTEL_PREPUSH_PG_URL=postgresql+psycopg://postgres@127.0.0.1:55432/postgres scripts/pre_push_check.sh"
  status=1
else
  pg_log=$(mktemp)
  if ! PYTHONPATH="$(pwd)" APP_ENV=test SESSION_SECRET="${SESSION_SECRET:-x0123456789abcdef0123456789abcdef}" \
       HOTEL_PREPUSH_PG_URL="$HOTEL_PREPUSH_PG_URL" PREPUSH_CHANGED_FILES="$(git diff --name-only "$base"...HEAD)" \
       "${PYTHON:-python3}" scripts/prepush_pg_run.py >"$pg_log" 2>&1; then
    echo "FAIL: the PostgreSQL acceptance list did not pass. Its own output follows:"
    sed 's/^/  /' "$pg_log"
    status=1
  else
    # The skip is part of the result: a file that did not run must say so, or a green gate reads as if it ran.
    grep -a "^skipped" "$pg_log" | sed 's/^/  /'
    echo "postgresql acceptance: $(tail -1 "$pg_log")"
  fi
  rm -f "$pg_log"
fi

coverage_summary
mark "done"
# One verdict line, and the exit code in a file: a run started with setsid outlives the shell that started it, so the
# caller reads the verdict from here instead of guessing from a process that may still be running.
if [ "$status" -eq 0 ]; then
  echo "GATE RESULT: PASS (${files_checked} files, ${tests_run} tests, ${gates_run} gates)"
else
  echo "GATE RESULT: FAIL (${files_checked} files, ${tests_run} tests, ${gates_run} gates)"
fi
printf '%s\n' "$status" > "${PREPUSH_RESULT_FILE:-/tmp/prepush_gate.exit}"
exit "$status"
