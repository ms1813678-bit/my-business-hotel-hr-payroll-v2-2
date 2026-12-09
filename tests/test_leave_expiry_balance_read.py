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
def test_a_pass_that_cannot_run_is_reported_as_a_failure_not_as_a_grant_waiting_for_hr(prior_year):
    """A real failure and "a grant needs HR" are different states with different sentences (Main, 9 Dec 2026).

    This test used to pin the old merged behaviour: every failure was also appended to needs_review, so
    "تعذر تشغيل مراجعة المنح المنتهية" could never appear on the sheet because the review count always won.
    """
    db, call, _usage, _review = prepared_expiry(prior_year, 'W')
    employee_id, leave_type_id = call['employee_id'], call['leave_type_id']
    view = expiry_aware_balance(db, employee_id=employee_id, leave_type_id=leave_type_id, as_of='2026-05-01', commit=False)
    assert view['balance'] is not None
    assert view['pass_failed'] and 'date' in view['pass_failed'].lower()
    assert review_count(view) == 0                     # a failure is not a grant waiting for HR
    assert view['preparing'] is False


def test_a_busy_pass_shows_no_number_at_all_and_never_the_raw_ledger(monkeypatch):
    """While the startup pass still holds the lock after the wait, the screen says "preparing" and prints no number.

    The raw ledger is never a fallback: a number that is too high is worse than "wait a moment" (Main, 9 Dec 2026).
    """
    import app.leave_expiry_balance as module
    from app.db import SessionLocal
    db = SessionLocal()          # the pass is refused before it reads a row, so any ids do here

    class LockNotAvailable(Exception):
        pass

    def busy(*_a, **_k):
        raise LockNotAvailable('canceling statement due to lock timeout')

    monkeypatch.setattr(module, 'expire_due_grants', busy)
    monkeypatch.setattr(module, 'LOCK_WAIT_SECONDS', 0.0)
    try:
        view = expiry_aware_balance(db, employee_id=1, leave_type_id=1, as_of='2026-05-01', commit=False)
    finally:
        db.close()
    assert view['preparing'] is True
    assert view['balance'] is None                    # no number, not the raw ledger
    assert review_count(view) == 0 and view['pass_failed'] is None


def test_a_read_opened_while_the_startup_pass_runs_waits_for_it_instead_of_reading_straight_away():
    """The reviewer's P2 case: the first screen after any restart raced the startup pass and showed the raw ledger.

    Here the process lock the startup pass really takes is held for half a second and then released, so this proves the
    read path waits for the pass before it reads. What it does not prove: that the number after the wait is right, which
    the PostgreSQL fixtures in this file measure separately.
    """
    import threading
    import time as _time
    import app.leave_carry_expiry_auto as auto
    from app.db import SessionLocal
    db = SessionLocal()
    assert auto._PASS_LOCK.acquire(timeout=1), 'the pass lock should be free in a test'
    released = threading.Timer(0.5, auto._PASS_LOCK.release)
    released.start()
    try:
        started = _time.monotonic()
        view = expiry_aware_balance(db, employee_id=1, leave_type_id=1, as_of='2026-05-01', commit=False)
        waited = _time.monotonic() - started
    finally:
        released.cancel()
        if auto._PASS_LOCK.locked():
            auto._PASS_LOCK.release()
        db.close()
    assert waited >= 0.4, waited          # it waited for the pass instead of reading the ledger straight away
    assert view['preparing'] is False
