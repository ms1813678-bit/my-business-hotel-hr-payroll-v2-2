"""A leave request may end in the coming year, and the draft is created through the real service (Main, 9 Dec 2026).

Every earlier test of the year split built its own LeaveRecord, so none of them noticed that `create_leave_draft`
refused any request whose end date left the draft year: the split code could never run from the screen. These tests
call the service on Postgres.
"""
import os
from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.leave_workflow import LeaveDraftError, create_leave_draft, leave_draft_year
from app.models import Department, Employee, LeaveRecord, LeaveType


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
                             hire_date=date(2020, 1, 1), basic_salary=D("6000"), daily_hours=D("8"),
                             sync_uid=str(uuid4())))
        session.flush()
        yield session
        session.rollback()


def _annual(db) -> LeaveType:
    return db.scalars(select(LeaveType).where(LeaveType.code == "annual")).one()


def _employee(db) -> Employee:
    return db.scalars(select(Employee).order_by(Employee.id.desc())).first()


def _draft(db, start, end, days):
    return create_leave_draft(db, employee_id=_employee(db).id, leave_type_id=_annual(db).id, start_date=start,
                              end_date=end, charged_days=D(days), reason="Synthetic cross-year request",
                              actor="synthetic")


def test_a_request_that_ends_in_the_coming_year_is_accepted(db):
    year = leave_draft_year()
    record = _draft(db, date(year, 12, 29), date(year + 1, 1, 3), 6)
    assert (record.start_date, record.end_date) == (date(year, 12, 29), date(year + 1, 1, 3))
    assert record.status == "draft"


def test_a_request_wholly_in_the_coming_year_is_refused(db):
    year = leave_draft_year()
    with pytest.raises(LeaveDraftError) as refused:
        _draft(db, date(year + 1, 1, 3), date(year + 1, 1, 5), 3)
    assert refused.value.code == "year"


def test_a_request_starting_in_a_previous_year_is_refused(db):
    year = leave_draft_year()
    with pytest.raises(LeaveDraftError) as refused:
        _draft(db, date(year - 1, 12, 29), date(year, 1, 3), 6)
    assert refused.value.code in {"year", "dates"}


def test_the_whole_path_from_draft_to_two_ledger_rows_works(db):
    """Draft, confirm, then the ledger: the split has to work from the real entry point, not only from a built row."""
    from app.leave_workflow import confirm_leave
    from app.models import LeaveBalanceTransaction

    year = leave_draft_year()
    record = _draft(db, date(year, 12, 29), date(year + 1, 1, 3), 6)
    confirm_leave(db, record, actor="synthetic",
                  identity={"actor_id": "synthetic", "session_id": "synthetic-session", "session_version": 0,
                            "expected_epoch": 0},
                  overdraft_approval=dict(reason='Synthetic HR approval of an above-balance request', approved_by='synthetic'))
    db.flush()
    rows = db.scalars(select(LeaveBalanceTransaction)
                      .where(LeaveBalanceTransaction.leave_record_id == record.id)
                      .order_by(LeaveBalanceTransaction.id)).all()
    assert [row.earning_year for row in rows] == [year, year + 1]
    assert sum(D(row.days_delta) for row in rows) == D("-6")
