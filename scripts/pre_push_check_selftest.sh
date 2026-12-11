#!/bin/bash
# The gate cannot prove by passing that it looked. This runs the paths where it must refuse, which are the ones that
# keep it from passing while covering nothing. No database and no suite: seconds, so CI can run it on every push.
#
# Usage: scripts/pre_push_check_selftest.sh        exits 0 only when every refusal below happened and said why.
set -u
cd "$(dirname "$0")/.." || exit 1

failures=0
expect_refusal() {
  description="$1"
  shift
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

echo "gate selftest: $((3 - failures))/3 refusal paths refused"
[ "$failures" -eq 0 ] || exit 1
exit 0
