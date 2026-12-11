#!/bin/bash
# The gate cannot prove by passing that it looked. This runs the paths where it must refuse, which are the ones that
# keep it from passing while covering nothing. No database and no suite: seconds, so CI can run it on every push.
#
# Usage: scripts/pre_push_check_selftest.sh        exits 0 only when every refusal below happened and said why.
set -u
cd "$(dirname "$0")/.." || exit 1

failures=0
total=0
expect_refusal() {
  description="$1"
  shift
  total=$((total + 1))
  output=$("$@" 2>&1)
  rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "FAIL: $description exited 0, so the gate passed while covering nothing"
    printf '%s\n' "$output" | sed 's/^/  /'
    failures=$((failures + 1))
  elif [ -z "$output" ]; then
    echo "FAIL: $description refused without saying why"
    failures=$((failures + 1))
  else
    echo "ok: $description refused (exit $rc) - $(printf '%s\n' "$output" | tail -1)"
  fi
}

expect_refusal "a base that is not a commit" bash scripts/pre_push_check.sh deadbeefcafe
expect_refusal "an empty diff between base and HEAD" bash scripts/pre_push_check.sh HEAD
expect_refusal "a run whose coverage is zero" bash scripts/pre_push_check.sh --coverage-selftest

# The explicit base is how the gate is run over a whole branch on the bytes a fresh clone checked out. It has to refuse
# the same ways, and an empty diff there is a wrong base, not "nothing to check".
expect_refusal "--base with no commit after it" bash scripts/pre_push_check.sh --base
expect_refusal "an explicit --base that is not a commit" bash scripts/pre_push_check.sh --base deadbeefcafe
expect_refusal "an explicit --base with an empty diff" bash scripts/pre_push_check.sh --base HEAD
expect_refusal "an unknown option" bash scripts/pre_push_check.sh --nope

# An explicit base that is empty must say so in its own words: "nothing differs" reads like a clean branch, and the
# whole point of the mode is that the caller named the commit on purpose.
total=$((total + 1))
explicit_output=$(bash scripts/pre_push_check.sh --base HEAD 2>&1)
if printf '%s\n' "$explicit_output" | grep -q "named explicitly and nothing differs"; then
  echo "ok: an explicit base with an empty diff names the explicit base, not a clean branch"
else
  echo "FAIL: an explicit base with an empty diff refused without saying the base was named explicitly"
  printf '%s\n' "$explicit_output" | sed 's/^/  /'
  failures=$((failures + 1))
fi

# An early refusal must still leave the verdict and the exit code behind: a detached run whose exit file never appears
# reads as still running, which is what a clone that refused at the diff did on 11 Dec 2026.
total=$((total + 1))
result_file=$(mktemp)
PREPUSH_RESULT_FILE="$result_file" bash scripts/pre_push_check.sh --base HEAD > /dev/null 2>&1
if [ "$(cat "$result_file" 2>/dev/null)" = "1" ]; then
  echo "ok: an early refusal wrote its exit code to PREPUSH_RESULT_FILE"
else
  echo "FAIL: an early refusal left no exit code in PREPUSH_RESULT_FILE"
  failures=$((failures + 1))
fi
rm -f "$result_file"

echo "gate selftest: $((total - failures))/$total refusal paths refused"
[ "$failures" -eq 0 ] || exit 1
exit 0
