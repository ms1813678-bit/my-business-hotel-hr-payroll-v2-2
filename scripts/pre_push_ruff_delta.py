"""Ruff errors this branch adds, not the ones it inherits.

Several files a change touches carry lint debt from before it, and reformatting them inside a money change would bury
the change itself. So the same files are linted twice: as they stand at the base, and as they stand now. Only a code
that appears more often now is an error this branch adds. Run through scripts/pre_push_check.sh.
"""
from __future__ import annotations

import collections
import os
import re
import subprocess
import sys
import tempfile

RUFF = os.environ.get("RUFF", "ruff")
LINE = re.compile(r"^\S+:\d+:\d+: ([A-Z]+\d+)", re.MULTILINE)


def _codes(paths: list[str]) -> collections.Counter:
    if not paths:
        return collections.Counter()
    out = subprocess.run([RUFF, "check", "--output-format=concise", *paths], capture_output=True, text=True,
                         check=False).stdout
    return collections.Counter(LINE.findall(out))


def _base_codes(base: str, files: list[str]) -> collections.Counter:
    with tempfile.TemporaryDirectory() as tmp:
        copies = []
        for name in files:
            blob = subprocess.run(["git", "show", f"{base}:{name}"], capture_output=True, text=True, check=False)
            if blob.returncode != 0:
                continue
            target = os.path.join(tmp, name.replace("/", "_"))
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(blob.stdout)
            copies.append(target)
        return _codes(copies)


def main() -> int:
    base, files = sys.argv[1], sys.argv[2:]
    added = _codes(files) - _base_codes(base, files)
    for code, count in sorted(added.items()):
        print(f"{code} x{count}")
    return 1 if added else 0


if __name__ == "__main__":
    raise SystemExit(main())
