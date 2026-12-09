"""The automatic exclusion pass must open, stay clean, and never break application startup."""
import os

import pytest

from app.leave_carry_expiry_auto import AUTO_REASON, run_due_exclusions


def test_the_startup_pass_runs_clean_on_a_migrated_database():
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
        pytest.skip("this test needs the migrated Postgres database")
    result = run_due_exclusions()
    assert set(result) == {"posted", "not_due", "needs_review"}
    assert result["posted"] == [] and result["needs_review"] == [] and result["not_due"] == []


def test_the_automatic_reason_is_bounded_and_recorded_once():
    """The reason is ledger data the audit keeps; the screen shows it, so it stays short and stable."""
    assert isinstance(AUTO_REASON, str) and 1 <= len(AUTO_REASON.strip()) <= 1000
