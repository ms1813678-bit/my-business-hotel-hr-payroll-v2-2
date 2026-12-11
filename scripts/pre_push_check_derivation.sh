#!/bin/bash
# The gate's derived test list, printed one path per line, for the CI coverage job.
#
# Same rule as scripts/pre_push_check.sh: the files that read the reason table, plus the tests that name a template or
# a route module this branch changed. Kept in one place so the job and the gate cannot drift apart.
#
# Usage: scripts/pre_push_check_derivation.sh [base-ref]
set -u
cd "$(dirname "$0")/.." || exit 1
base="${1:?name a base commit}"

touched=()
while IFS= read -r t; do
  [ -n "$t" ] || continue
  touched+=("$t")
  case "$t" in
    *.html)
      stem=${t%.html}
      case "$stem" in *_*) touched+=("$(printf '%s' "$stem" | tr '_' '-')") ;; esac ;;
    *.py) touched+=("${t%.py}") ;;
  esac
done < <(git diff --name-only "$base"...HEAD | grep -E '^(app/templates/|app/.*_routes\.py)' | sed 's#^app/templates/##; s#^app/##')

{ grep -lE "attendance_reasons|threeway_text" tests/test_*.py
  if [ "${#touched[@]}" -gt 0 ]; then
    grep -lF -f <(printf '%s\n' "${touched[@]}") tests/test_*.py
  fi
} | sort -u
