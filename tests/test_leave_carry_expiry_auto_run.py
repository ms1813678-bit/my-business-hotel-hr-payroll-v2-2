"""The automatic exclusion pass must open, stay clean, and never break application startup."""
import os

import pytest

from app.leave_carry_expiry_auto import AUTO_REASON_CODE, run_due_exclusions


def test_the_startup_pass_runs_clean_on_a_migrated_database():
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
        pytest.skip("this test needs the migrated Postgres database")
    result = run_due_exclusions()
    assert set(result) == {"posted", "not_due", "needs_review"}
    assert result["posted"] == [] and result["needs_review"] == [] and result["not_due"] == []


def test_the_automatic_reason_is_a_code_the_three_languages_render():
    """A stored sentence would be wrong in two of the three languages, so the ledger keeps a code."""
    from app.audit_display import system_reason
    assert AUTO_REASON_CODE == 'carry_expiry_auto'
    arabic = system_reason(AUTO_REASON_CODE, 'ar')
    english = system_reason(AUTO_REASON_CODE, 'en')
    chinese = system_reason(AUTO_REASON_CODE, 'zh')
    assert arabic != AUTO_REASON_CODE and arabic != english and english != chinese
    assert english.strip() and chinese.strip() and 'carry_expiry' not in english
    # An ordinary human reason is passed through untouched.
    assert system_reason('سبب كتبه الموظف', 'en') == 'سبب كتبه الموظف'
