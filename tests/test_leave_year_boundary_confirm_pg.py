"""Confirming a leave request that crosses the year boundary writes two ledger rows on a real database.

The first version of this fix passed on SQLite while a real database refused the second row: the unique key was still
(leave_record_id, transaction_type), so a request from 29 December to 3 January could only ever write one row (review
of 0140, 9 Dec 2026). This test calls `confirm_leave` itself, on Postgres, because that is where the key exists.
"""
import os
from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.leave_workflow import cancel_leave, confirm_leave
from app.models import Department, Employee, LeaveBalanceTransaction, LeaveRecord, LeaveType


@pytest.fixture()
def db():
    url = os.environ.get("DATABASE_URL")
    if not url or not url.startswith("postgresql"):
        pytest.skip("this test needs the migrated Postgres database")
    engine = create_engine(url)
    with Session(engine) as session:
        dep = Department(name=f"Reception-{uuid4().hex[:8]}")
        session.add(dep)
        session.flush()
        session.add(Employee(code=f"E-{uuid4().hex[:8]}", full_name="Synthetic", department_id=dep.id, position="p",
                             hire_date=date(2024, 1, 1), basic_salary=D("6000"), daily_hours=D("8"),
                             sync_uid=str(uuid4())))
        session.flush()
        yield session
        session.rollback()


def _annual(db) -> LeaveType:
    return db.scalars(select(LeaveType).where(LeaveType.code == "annual")).one()


def _record(db, start, end, days) -> LeaveRecord:
    employee = db.scalars(select(Employee).order_by(Employee.id.desc())).first()
    record = LeaveRecord(employee_id=employee.id, leave_type_id=_annual(db).id, start_date=start, end_date=end,
                         calendar_days=days, charged_days=D(days), reason="Synthetic year boundary",
                         status="draft", created_by="synthetic")
    db.add(record)
    db.flush()
    return record


IDENTITY = {"actor_id": "synthetic", "session_id": "synthetic-session", "session_version": 0, "expected_epoch": 0}


def _rows(db, record):
    db.flush()
    return db.scalars(select(LeaveBalanceTransaction)
                      .where(LeaveBalanceTransaction.leave_record_id == record.id)
                      .order_by(LeaveBalanceTransaction.id)).all()


def test_confirming_a_request_across_the_year_writes_one_row_per_year(db):
    record = _record(db, date(2026, 12, 29), date(2027, 1, 3), 6)
    # No balance in this fixture: the deduction is above the available days, so HR approves it explicitly
    # (Main, 9 Dec 2026). These tests are about how the days split across earning years, not about approval.
    confirm_leave(db, record, actor="synthetic", identity=IDENTITY,
                  overdraft_approval=dict(reason='Synthetic HR approval of an above-balance request', approved_by='synthetic'))
    rows = _rows(db, record)
    assert [row.earning_year for row in rows] == [2026, 2027]
    assert [row.transaction_type for row in rows] == ["leave_use", "leave_use"]
    assert sum(D(row.days_delta) for row in rows) == D("-6")
    assert {row.leave_record_id for row in rows} == {record.id}


def test_cancelling_that_request_reverses_both_rows(db):
    record = _record(db, date(2026, 12, 29), date(2027, 1, 3), 6)
    # No balance in this fixture: the deduction is above the available days, so HR approves it explicitly
    # (Main, 9 Dec 2026). These tests are about how the days split across earning years, not about approval.
    confirm_leave(db, record, actor="synthetic", identity=IDENTITY,
                  overdraft_approval=dict(reason='Synthetic HR approval of an above-balance request', approved_by='synthetic'))
    cancel_leave(db, record, actor="synthetic", reason="Synthetic cancel")
    rows = _rows(db, record)
    reversals = [row for row in rows if row.transaction_type == "leave_reversal"]
    assert [row.earning_year for row in reversals] == [2026, 2027]
    assert sum(D(row.days_delta) for row in rows) == D("0")


def test_a_request_inside_one_year_still_writes_one_row(db):
    record = _record(db, date(2026, 3, 2), date(2026, 3, 4), 3)
    # No balance in this fixture: the deduction is above the available days, so HR approves it explicitly
    # (Main, 9 Dec 2026). These tests are about how the days split across earning years, not about approval.
    confirm_leave(db, record, actor="synthetic", identity=IDENTITY,
                  overdraft_approval=dict(reason='Synthetic HR approval of an above-balance request', approved_by='synthetic'))
    rows = _rows(db, record)
    assert len(rows) == 1 and rows[0].earning_year == 2026 and D(rows[0].days_delta) == D("-3")


def test_cancelling_after_the_dates_changed_reverses_what_was_posted(db):
    """Cancellation reverses the rows that exist, not a fresh split of the record's current dates (review, 9 Dec 2026)."""
    record = _record(db, date(2026, 12, 29), date(2027, 1, 3), 6)
    # No balance in this fixture: the deduction is above the available days, so HR approves it explicitly
    # (Main, 9 Dec 2026). These tests are about how the days split across earning years, not about approval.
    confirm_leave(db, record, actor="synthetic", identity=IDENTITY,
                  overdraft_approval=dict(reason='Synthetic HR approval of an above-balance request', approved_by='synthetic'))
    posted = [row for row in _rows(db, record) if row.transaction_type == "leave_use"]
    # The dates are edited afterwards: a fresh split would now land differently.
    record.start_date = date(2026, 12, 1)
    record.end_date = date(2027, 2, 28)
    record.calendar_days = 90
    db.flush()
    cancel_leave(db, record, actor="synthetic", reason="Synthetic cancel after edit")
    rows = _rows(db, record)
    reversals = [row for row in rows if row.transaction_type == "leave_reversal"]
    assert [(r.earning_year, D(r.days_delta)) for r in reversals] == [
        (r.earning_year, -D(r.days_delta)) for r in posted]
    assert sum(D(row.days_delta) for row in rows) == D("0"), "nothing of the original may stay in the ledger"
