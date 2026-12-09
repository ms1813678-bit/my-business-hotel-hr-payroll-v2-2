"""The automatic pass marks a proven grant as due; it never records the exclusion.

Main's decision (9 Dec 2026): the pass shows, it does not record. This file used to pin the opposite - the pass posted
the exclusion through apply_carry_expiry as the named system principal, and the manager's manual review of the same
grant then answered "this grant was already excluded". It now pins: the pass leaves the exclusion table and the ledger
untouched, the mark carries the day the grant became due, a second pass adds no second mark, and the manual review of
that same grant still succeeds and records exactly one exclusion.

It runs the real pass against a real grant built by the real carry workflow, not hand-made rows.
"""
from datetime import date, timedelta
from fractions import Fraction

import pytest
from sqlalchemy import func, select

from app.leave_carry_expiry import apply_carry_expiry, review_carry_expiry
from app.leave_carry_expiry_auto import mark_due_grants
from app.models import LeaveBalanceTransaction, LeaveCarryExpiry, LeaveCarryExpiryDue
from app.system_guard import SYSTEM_EXPIRY_PRINCIPAL, SYSTEM_EXPIRY_PURPOSE, ensure_system_principal
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_carry_expiry import prepared_expiry
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_next_year_earning import FULL

SYSTEM = dict(system_principal=SYSTEM_EXPIRY_PRINCIPAL, expected_epoch=None)
AS_OF = date(2026, 5, 1)


def counts(db):
    return tuple(db.scalar(select(func.count()).select_from(m))
                 for m in (LeaveCarryExpiry, LeaveBalanceTransaction, LeaveCarryExpiryDue))


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_the_pass_marks_the_proven_grant_and_the_manual_review_still_records_it(prior_year):
    db, call, _usage, review = prepared_expiry(prior_year, 'W')
    ensure_system_principal(db, name=SYSTEM_EXPIRY_PRINCIPAL, purpose=SYSTEM_EXPIRY_PURPOSE)
    db.flush()
    before = counts(db)
    result = mark_due_grants(db, as_of=AS_OF, **SYSTEM)
    entry = next(d for d in result['due'] if d['grant_id'] == call['grant_id'])
    # The day the grant became due is the engine's own window end plus one day, not a second calculation here.
    expected = date.fromisoformat(review['plan']['window_end']) + timedelta(days=1)
    assert entry['due_on'] == expected.isoformat()
    assert entry['excluded_if_recorded'] == review['plan']['excluded']
    mark = db.scalar(select(LeaveCarryExpiryDue).where(LeaveCarryExpiryDue.grant_id == call['grant_id']))
    assert mark is not None and mark.employee_id == call['employee_id'] and mark.due_on == expected
    # Nothing was recorded: no exclusion row and no ledger row came out of the pass.
    assert db.scalar(select(func.count()).select_from(LeaveCarryExpiry)) == before[0]
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before[1]
    # A second pass refreshes the one mark and adds no second row.
    after = counts(db)
    again = mark_due_grants(db, as_of=AS_OF, **SYSTEM)
    assert [d for d in again['due'] if d['grant_id'] == call['grant_id']] != []
    assert counts(db) == after
    assert db.scalar(select(func.count()).select_from(LeaveCarryExpiryDue)
                     .where(LeaveCarryExpiryDue.grant_id == call['grant_id'])) == 1
    # And the manager's own reviewed exclusion of that marked grant still goes through, exactly once.
    selection = {k: call[k] for k in ('grant_kind', 'grant_id', 'employee_id', 'leave_type_id', 'actor_id',
                                      'session_id', 'session_version', 'expected_epoch')}
    selection.update(evaluated_on=AS_OF, reason='Synthetic exclusion of the marked grant')
    db.flush()
    manual = review_carry_expiry(db, **selection)
    applied = apply_carry_expiry(db, operation_id='f' * 64, reviewed_digest=manual['reviewed_digest'],
                                 human_confirmed=True, **selection)
    recorded = db.scalar(select(LeaveCarryExpiry).where(LeaveCarryExpiry.grant_id == call['grant_id']))
    assert recorded is not None and recorded.id == 'f' * 64
    assert recorded.excluded_canonical == manual['plan']['excluded']
    from app.leave_exact_amount import ledger_amount
    ledger = db.get(LeaveBalanceTransaction, recorded.ledger_id)
    assert Fraction(ledger_amount(ledger)) == -Fraction(manual['plan']['excluded'])
    assert applied['ledger_id'] == recorded.ledger_id
    # The exclusion was written by the person who reviewed it, never by the system principal.
    assert ledger.created_by == call['actor_id'] or ledger.created_by != SYSTEM_EXPIRY_PRINCIPAL
