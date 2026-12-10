#!/bin/bash
# Two checks that must pass before a push, because both have failed after one.
#
# 1. Every tracked tests/test_*.py has a measured weight in scripts/ci_linux_seconds.json. The Linux plan refuses to
#    distribute an unweighted file and the run dies in planning, so a missing weight means the push tests nothing.
# 2. ruff on the Python files this branch changes. A lint error is cheaper to find here than in a ninety-minute run.
#
# Usage: scripts/pre_push_check.sh [base-ref]        base-ref defaults to origin/ui-overhaul
#        RUFF=/path/to/ruff to pick a specific ruff binary (default: ruff on PATH)
set -u
cd "$(dirname "$0")/.." || exit 1
base="${1:-origin/ui-overhaul}"
status=0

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

changed=$(git diff --name-only "$base"...HEAD -- '*.py' 2>/dev/null)
if [ -n "$changed" ]; then
  if ! "${RUFF:-ruff}" check $changed; then
    echo "FAIL: ruff reports errors in files this branch changes"
    status=1
  fi
fi

[ "$status" -eq 0 ] && echo "pre-push checks passed (weights cover every test file, ruff clean on changed files)"
exit "$status"
