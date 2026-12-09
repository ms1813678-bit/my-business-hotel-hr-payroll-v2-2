"""The balance a screen shows is read after the expiry engine has run, and the ledger stays raw.

Item 15 (Main, 9 Dec 2026): the number the employee sees must not count days whose window has closed, and
posting the exclusion must not wait for someone to press a button. One entry point runs the same engine the
manual route uses, then reads the raw ledger. A grant the engine cannot prove is reported for HR instead of
quietly lowering the number.
"""
from datetime import date
from fractions import Fraction

import pytest
from sqlalchemy import select

from app.leave_expiry_balance import expiry_aware_balance, review_count
from app.leave_ledger_read import ledger_balance
from app.models import LeaveCarryExpiry
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_carry_expiry import prepared_expiry
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_next_year_earning import FULL

AS_OF = date(2026, 5, 1)


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_the_read_posts_the_due_exclusion_and_the_balance_stops_counting_it(prior_year):
    db, call, _usage, review = prepared_expiry(prior_year, 'W')
    employee_id, leave_type_id = call['employee_id'], call['leave_type_id']
    raw = Fraction(ledger_balance(db, employee_id, leave_type_id))
    view = expiry_aware_balance(db, employee_id=employee_id, leave_type_id=leave_type_id, as_of=AS_OF, commit=False)
    assert view['needs_review'] == [] and view['pass_failed'] is None
    # The number the screen shows is the raw ledger minus exactly the proven exclusion, nothing else.
    assert Fraction(view['balance']) == raw - Fraction(review['plan']['excluded'])
    recorded = db.scalar(select(LeaveCarryExpiry).where(LeaveCarryExpiry.grant_id == call['grant_id']))
    assert recorded is not None and recorded.excluded_canonical == review['plan']['excluded']
    # Reading again posts nothing and returns the same number: no double deduction, no second row.
    again = expiry_aware_balance(db, employee_id=employee_id, leave_type_id=leave_type_id, as_of=AS_OF, commit=False)
    assert Fraction(again['balance']) == Fraction(view['balance'])
    assert [p for p in again['posted'] if p['grant_id'] == call['grant_id']] == []


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_a_pass_that_cannot_run_still_opens_the_screen_and_names_the_review(prior_year):
    """A failure to post is reported for HR; it never closes the page or hides the balance."""
    db, call, _usage, _review = prepared_expiry(prior_year, 'W')
    employee_id, leave_type_id = call['employee_id'], call['leave_type_id']
    view = expiry_aware_balance(db, employee_id=employee_id, leave_type_id=leave_type_id, as_of='2026-05-01', commit=False)
    assert view['balance'] is not None
    assert view['pass_failed'] and 'date' in view['pass_failed'].lower()
    assert review_count(view) == 1
    assert view['needs_review'][0]['refused'] == view['pass_failed']
