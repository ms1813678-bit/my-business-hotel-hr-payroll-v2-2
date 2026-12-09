"""The automatic due-marking pass must open, stay clean, and never break application startup."""
import os

import pytest

from app.leave_carry_expiry_auto import run_due_marks


def test_the_startup_pass_runs_clean_on_a_migrated_database():
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
        pytest.skip("this test needs the migrated Postgres database")
    result = run_due_marks()
    assert set(result) == {"due", "not_due", "needs_review"}
    assert result["due"] == [] and result["needs_review"] == [] and result["not_due"] == []
