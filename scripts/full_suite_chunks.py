"""Run the whole test tree one file at a time, resumably, and report one number: how many files ran and how many are red.

The suite is too big for one command here (it is cut off at 110 s), so this walks tests/ file by file in its own
process, appends each result to a TSV, and stops when its time budget is used up. Run it again to continue: files
already in the TSV are skipped. One process per file also means a file cannot fail because of another file's rows.

Usage: python scripts/full_suite_chunks.py [--budget 85] [--per-file 150]
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "suite-results.tsv"
PYTHON = sys.executable


def acceptance_files() -> set:
    """The files the PostgreSQL acceptance workflow runs, each in its own freshly migrated database.

    They are not runnable against the one shared test database: several insert fixed fixture rows and some refuse
    any other database name. Reading them out of the workflow script keeps one list, not a second copy.
    """
    script = (ROOT / "scripts" / "run_pg_acceptance.sh").read_text(encoding="utf-8")
    return set(re.findall(r"(tests/[A-Za-z0-9_./-]+\.py)", script))


def test_files() -> list[Path]:
    files = []
    for path in sorted((ROOT / "tests").rglob("*.py")):
        name = path.name
        if name.startswith("__"):
            continue
        # A test module either starts with test_ or defines tests inside a plain name (the CI runs those too).
        text = path.read_text(encoding="utf-8", errors="ignore")
        if name.startswith("test_") or "\ndef test_" in text or text.startswith("def test_"):
            files.append(path.relative_to(ROOT))
    return files


def done() -> dict:
    if not RESULTS.exists():
        return {}
    out = {}
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) >= 5:
            out[parts[0]] = parts[1]
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--budget", type=int, default=85)
    parser.add_argument("--per-file", type=int, default=150)
    args = parser.parse_args()
    files = test_files()
    finished = done()
    own_harness = acceptance_files()
    started = time.time()
    ran = 0
    for rel in files:
        key = str(rel)
        if key in own_harness or key in finished:
            continue
        if time.time() - started > args.budget:
            break
        began = time.time()
        try:
            proc = subprocess.run([PYTHON, "-m", "pytest", key, "-q", "-p", "no:cacheprovider", "--tb=no"],
                                  cwd=ROOT, capture_output=True, text=True, timeout=args.per_file,
                                  env={**os.environ})
            tail = [line for line in proc.stdout.strip().splitlines() if line.strip()]
            summary = tail[-1] if tail else ""
            status = "pass" if proc.returncode == 0 else ("skip" if "no tests ran" in summary else "red")
        except subprocess.TimeoutExpired:
            summary = f"timed out after {args.per_file}s"
            status = "timeout"
        seconds = round(time.time() - began, 1)
        with RESULTS.open("a", encoding="utf-8") as handle:
            handle.write(f"{key}\t{status}\t{seconds}\t{summary}\t\n")
        ran += 1
        print(f"{status:8} {seconds:6.1f}s {key} :: {summary[:110]}", flush=True)
    finished = done()
    plain = [path for path in files if str(path) not in own_harness]
    total = len(plain)
    red = sum(1 for key, value in finished.items() if key not in own_harness and value in ("red", "timeout"))
    print(f"\n== plain suite: {len([k for k in finished if k not in own_harness])} of {total} files ran, {red} red; "
          f"{ran} in this chunk; {len(own_harness)} files belong to the acceptance workflow's own harness")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
