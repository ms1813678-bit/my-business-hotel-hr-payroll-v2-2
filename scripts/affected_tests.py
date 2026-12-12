"""The test files that use something this branch changed, printed one per line.

The gate derives tests from changed templates and route modules, which missed a plain module: `app/audit_values.py`
changed its audit text from `Chef` to `position=Chef`, a test that asserts the old shape was pushed unrun, and CI found
it (12 Dec 2026). This reads the diff, maps every changed line to the function or class that encloses it, and prints the
test files that name that symbol or import that module.

    python scripts/affected_tests.py <base>

Exit code 0 always: an empty list is printed as nothing, and the gate decides what an empty list means.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=False).stdout


def changed_app_files(base: str) -> list[str]:
    out = _git("diff", "--name-only", f"{base}...HEAD", "--", "app")
    return [line for line in out.splitlines() if line.endswith(".py")]


def changed_lines(base: str, path: str) -> set[int]:
    """The new-side line numbers this branch added or rewrote in one file."""
    numbers: set[int] = set()
    diff = _git("diff", "-U0", f"{base}...HEAD", "--", path)
    for line in diff.splitlines():
        if not line.startswith("@@"):
            continue
        # @@ -a,b +c,d @@
        new = line.split("+", 1)[1].split(" ", 1)[0]
        start, _, count = new.partition(",")
        first = int(start)
        length = int(count) if count else 1
        numbers.update(range(first, first + max(length, 1)))
    return numbers


def route_paths(source: str) -> set[str]:
    """Every route path the module declares. A change to a module's routes reaches the scripts that drive them, which
    is how two acceptance scripts broke unseen: they call the routes and their names do not start with test_."""
    declared = set(re.findall(r"""@(?:app|router|api)\.(?:get|post|put|delete|patch)\(\s*["']([^"']{4,})["']""",
                              source))
    # A module may declare its route from a variable (`@router.get(root)`), so the literals the module holds count too,
    # cut at the first placeholder: /leave/termination-decision/{selection_id} is reached as /leave/termination-decision.
    for literal in re.findall(r"""["'](/[^"'\s]{5,})["']""", source):
        declared.add(literal.split("{", 1)[0].rstrip("/"))
    return {path for path in declared if len(path) >= 6}


def enclosing_symbols(source: str, lines: set[int]) -> set[str]:
    """The names of the functions and classes whose bodies cover any of these line numbers."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    found: set[str] = set()

    def walk(node) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = child.lineno
                end = getattr(child, "end_lineno", start) or start
                if any(start <= number <= end for number in lines):
                    found.add(child.name)
                walk(child)
            else:
                walk(child)

    walk(tree)
    return found


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    base = argv[0] if argv else "HEAD~1"
    # An acceptance script is a test file too: it drives the real routes, it is easy to forget because its name does
    # not start with test_, and two of them broke on product changes that no derived list covered (12 Dec 2026).
    candidates = sorted({*REPO.glob("tests/test_*.py"), *REPO.glob("tests/*acceptance*.py")})
    bodies = {path.name: path.read_text(encoding="utf-8", errors="replace") for path in candidates}
    wanted: dict[str, set[str]] = {}

    def add(test: str, reason: str) -> None:
        wanted.setdefault(test, set()).add(reason)

    for path in changed_app_files(base):
        module = Path(path).stem
        source = (REPO / path).read_text(encoding="utf-8", errors="replace")
        # The module is matched through its import form, never as a bare word: `main` as a substring selects the suite.
        import_forms = (f"app.{module} import", f"import app.{module}", f"app.{module}.", f"from app import {module}")
        importers = [test for test, body in bodies.items() if any(form in body for form in import_forms)]
        if len(importers) > 40:
            # app.main is imported by most of the suite: selecting on it selects everything, which is the same as
            # selecting nothing. Its changed symbols below are the narrow signal.
            print(f"  skipped module {module} ({len(importers)} files import it; too broad)", file=sys.stderr)
        else:
            for test in importers:
                add(test, f"imports {module}")
        for route in sorted(route_paths(source)):
            hits = [test for test, body in bodies.items() if route in body]
            if len(hits) > 25:
                continue
            for test in hits:
                add(test, f"drives {route}")
        for symbol in sorted(enclosing_symbols(source, changed_lines(base, path))):
            if len(symbol) < 6:
                continue          # a short name matches half the suite, and a list that selects everything selects nothing
            hits = [test for test, body in bodies.items() if re.search(rf"\b{re.escape(symbol)}\b", body)]
            if len(hits) > 25:
                print(f"  skipped {symbol} ({len(hits)} files name it; too broad to select anything)", file=sys.stderr)
                continue
            for test in hits:
                add(test, symbol)
    for test in sorted(wanted):
        print(test)
        print(f"  because it names: {', '.join(sorted(wanted[test]))}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
