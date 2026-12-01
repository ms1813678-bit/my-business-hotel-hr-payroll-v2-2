"""H9 follow-up (Mo decided 1): reverse a posted carry/zero election, then correct, then re-carry.

TESTS ONLY, written first. They fail until app/leave_grant_reversal.py and migration 0112 exist.
Agreed interface (to implement):
  reverse_grant(db, *, kind, receipt_id, operation_id, reason, human_confirmed) -> dict
  kind in ('carry','zero'); reversal is a NEW row in leave_consumption_reversals, UNIQUE(kind, receipt_id);
  zero reversal posts an offsetting ledger credit (new leave_balance_transactions row);
  carry reversal posts no ledger row (the carry made none).
  Receipts get a `sequence` column (default 1); unique (employee, type, source_year, sequence);
  code allows one ACTIVE (unreversed) receipt per employee/type/year.
"""
from datetime import date
import pytest
from sqlalchemy import select, func, text
from sqlalchemy.exc import DBAPIError
from app.leave_carry_allocation_store import review_carry_allocation, record_carry_allocation
from app.models import LeaveCarryAllocation, AuditLog
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_leave_carry_allocation_store import call


def _carry(db, args, op):
    sel = call(args); rev = review_carry_allocation(db, **sel)
    return record_carry_allocation(db, operation_id=op, reviewed_digest=rev['reviewed_digest'], human_confirmed=True, **sel)


def _reverse(db, op, receipt, reason='Wrong carry, correcting the month', kind='carry'):
    from app.leave_grant_reversal import reverse_grant
    return reverse_grant(db, kind=kind, receipt_id=receipt, operation_id=op, reason=reason, human_confirmed=True)


def test_reverse_carry_keeps_original_and_audits(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    _reverse(db, 'a' * 64, 'e' * 64)
    assert db.scalar(select(func.count()).select_from(LeaveCarryAllocation)) == 1  # original stays readable
    assert db.scalar(text("select count(*) from leave_consumption_reversals where kind='carry' and receipt_id=:r"), {'r': 'e' * 64}) == 1
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == 'leave_grant_reversed')) == 1


def test_double_reversal_refused(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64); _reverse(db, 'a' * 64, 'e' * 64)
    with pytest.raises(ValueError, match='already reversed'):
        _reverse(db, 'b' * 64, 'e' * 64)


def test_reason_required(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    with pytest.raises(ValueError):
        _reverse(db, 'a' * 64, 'e' * 64, reason=' ')


def test_recarry_refused_while_live_and_allowed_after_reversal(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64)
    with pytest.raises(ValueError, match='already allocated'):
        _carry(db, args, 'f' * 64)
    _reverse(db, 'a' * 64, 'e' * 64)
    _carry(db, args, 'f' * 64)  # new receipt, sequence 2
    assert db.scalar(select(func.count()).select_from(LeaveCarryAllocation)) == 2


def test_reversal_row_is_append_only(prior_year):
    db, employee, kinds, args = prior_year
    _carry(db, args, 'e' * 64); _reverse(db, 'a' * 64, 'e' * 64)
    for sql in ('UPDATE leave_consumption_reversals SET reason=reason', 'DELETE FROM leave_consumption_reversals'):
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(sql))


def test_reversal_refused_after_the_carry_was_consumed(prior_year):
    # Needs a consumption row for the grant: builder adds the fixture (see leave_carry_consumptions).
    pytest.skip('fixture for a consumed carry still to be written by the next builder')


def test_month_correction_refused_without_reversal_and_accepted_after(prior_year):
    # Reuse the H9 test setup in tests for 6e28458 (month correction refusal), then reverse and expect acceptance.
    pytest.skip('wire to the H9 correction fixture (commit 6e28458) in the next builder')
