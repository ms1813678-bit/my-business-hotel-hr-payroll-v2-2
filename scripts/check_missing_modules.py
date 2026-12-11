"""Fail when the code imports a module that is not in the repository, unless the import is guarded.

`2042f8a5` shipped `from app.month_lock import month_lock` while `app/month_lock.py` was never added: the branch could
not be imported at all, and every test run in the working tree stayed green because the file was sitting there
untracked (11 Dec 2026). A green number that cannot be reproduced from a clean clone is worse than a red one, so this
check runs first in `scripts/pre_push_check.sh`.

A module that is expected to be absent passes only when the import is inside a `try` whose handlers catch ImportError
(or a broader exception): `tests/sync_harness/app_engine.py` imports `app.sync_session` that way, and that is the
difference between a guarded optional import and a missing file.

Usage: python scripts/check_missing_modules.py [--root PATH]
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

SCANNED_DIRS = ("app", "tests")
GUARD_EXCEPTIONS = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}


def _module_exists(root: Path, module: str) -> bool:
    relative = Path(*module.split("."))
    return (root / relative).with_suffix(".py").is_file() or (root / relative / "__init__.py").is_file()


def _catches_import_error(handler: ast.ExceptHandler) -> bool:
    kind = handler.type
    if kind is None:                                   # a bare `except:` guards everything
        return True
    if isinstance(kind, ast.Name):
        return kind.id in GUARD_EXCEPTIONS
    if isinstance(kind, ast.Tuple):
        return any(isinstance(element, ast.Name) and element.id in GUARD_EXCEPTIONS for element in kind.elts)
    return False


def _guarded_modules(tree: ast.AST) -> set[str]:
    """Every module named by an import inside a try that catches ImportError."""
    guarded: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try) or not any(_catches_import_error(handler) for handler in node.handlers):
            continue
        for child in ast.walk(node):
            if isinstance(child, ast.ImportFrom) and child.module:
                guarded.add(child.module)
            elif isinstance(child, ast.Import):
                guarded.update(alias.name for alias in child.names)
    return guarded


def _imported_app_modules(tree: ast.AST):
    """(line, module) for every `import app.X` and `from app.X import ...` in this file."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "app" or node.module.startswith("app."):
                yield node.lineno, node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "app" or alias.name.startswith("app."):
                    yield node.lineno, alias.name


def missing_unguarded(root: Path) -> list[str]:
    """One line per missing module imported without a guard, e.g. `app/main.py:11: app.month_lock`."""
    offenders: list[str] = []
    for directory in SCANNED_DIRS:
        for path in sorted((root / directory).rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (OSError, UnicodeDecodeError, SyntaxError):
                continue
            guarded = _guarded_modules(tree)
            for line, module in _imported_app_modules(tree):
                if module in guarded or _module_exists(root, module):
                    continue
                offenders.append(f"{path.relative_to(root)}:{line}: {module}")
    return offenders


def main(argv: list[str]) -> int:
    root = Path.cwd()
    if "--root" in argv:
        root = Path(argv[argv.index("--root") + 1]).resolve()
    offenders = missing_unguarded(root)
    if offenders:
        print("these imports name a module that is not in the repository, and the import is not guarded:")
        for line in offenders:
            print("  " + line)
        print("add the file to the commit, or guard the import with try/except ImportError if it is meant to be optional")
        return 1
    print("missing-module check: every imported app module exists, or the import is guarded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
