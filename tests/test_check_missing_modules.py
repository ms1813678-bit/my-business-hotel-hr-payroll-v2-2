"""The missing-module check has to tell a guarded optional import from a file nobody committed.

`2042f8a5` pushed `from app.month_lock import month_lock` without `app/month_lock.py`: the branch could not be
imported, while the working tree was green because the file was there untracked (11 Dec 2026).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _checker():
    spec = importlib.util.spec_from_file_location("check_missing_modules", ROOT / "scripts/check_missing_modules.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _posix(text: str) -> str:
    """The checker prints the path the operating system gives it: app\\attendance_workflow.py:1 on Windows. The test
    compares against the POSIX shape, so the separator is normalised here rather than removed from the checker - the
    checker must keep printing what the platform gives it (11 Dec 2026)."""
    return text.replace("\\", "/")


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_an_unguarded_import_of_a_missing_module_is_caught(tmp_path):
    """The exact shape that broke the pushed branch."""
    root = _tree(tmp_path, {
        "app/__init__.py": "",
        "app/attendance_workflow.py": "from app.month_lock import month_lock\n",
        "tests/__init__.py": "",
    })
    offenders = _checker().missing_unguarded(root)
    assert len(offenders) == 1
    assert "app.month_lock" in offenders[0] and "app/attendance_workflow.py:1" in _posix(offenders[0])


def test_a_guarded_import_of_a_missing_module_passes(tmp_path):
    """tests/sync_harness/app_engine.py imports app.sync_session inside try/except ImportError on purpose."""
    root = _tree(tmp_path, {
        "app/__init__.py": "",
        "tests/sync_harness/app_engine.py": (
            "try:\n"
            "    from app.sync_session import build_engine\n"
            "except ImportError:  # optional in the packaged build\n"
            "    build_engine = None\n"
        ),
        "tests/sync_harness/__init__.py": "",
    })
    assert _checker().missing_unguarded(root) == []


def test_a_present_module_is_never_flagged(tmp_path):
    root = _tree(tmp_path, {
        "app/__init__.py": "",
        "app/month_lock.py": "def month_lock(db, a, b):\n    return ''\n",
        "app/user.py": "from app.month_lock import month_lock\n",
    })
    assert _checker().missing_unguarded(root) == []


def test_the_repository_itself_has_no_unguarded_missing_module():
    """And the guarded case is really in the tree, so the pass is not vacuous."""
    assert _checker().missing_unguarded(ROOT) == []
    harness = (ROOT / "tests/sync_harness/app_engine.py").read_text(encoding="utf-8")
    assert "except ImportError" in harness and "app.sync_session" in harness
