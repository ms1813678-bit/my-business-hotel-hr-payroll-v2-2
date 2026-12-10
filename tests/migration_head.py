"""The one place that says what the migration head is.

Five migration tests each carried the head as its own literal, so adding `0128_review_figures` left all five asserting
`0127_absence_days_manual` and none of them said so until the suite ran on a live database (Main, 8 Dec 2026). They
read HEAD from here now, and tests/test_migration_logging.py fails the moment a migration file in
alembic/versions/ is missing from the chain, so the next migration fails in one place instead of five.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ROOT / 'alembic' / 'versions'

# Used to pin 0146_sync_conflict_snapshot; it pins 0148_payroll_item_day_rates now that the batch adds it. A new
# migration updates this line in the same commit that adds it (Main, 10 Dec 2026: 0148 shipped with the old head
# here and the whole migration group failed on the push).
HEAD = '0148_payroll_item_day_rates'


def script_directory():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(ROOT / 'alembic.ini')))


def chain() -> list[str]:
    """Every revision alembic knows, newest first, including the merges' two-parent joins."""
    return [revision.revision for revision in script_directory().walk_revisions()]


def heads() -> list[str]:
    return list(script_directory().get_heads())


def declared_revisions() -> set[str]:
    """The revision ids written in the migration files themselves, read without alembic."""
    found: set[str] = set()
    for path in sorted(VERSIONS.glob('*.py')):
        match = re.search(r"^revision\s*=\s*['\"]([^'\"]+)['\"]", path.read_text(encoding='utf-8'), re.M)
        if match:
            found.add(match.group(1))
    return found
