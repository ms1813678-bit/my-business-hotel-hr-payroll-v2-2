"""Excel-only attendance setting: roles, audit, duplicates, clear, and no lateness money for a flagged person."""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import attendance_excel_only as eo
from app.models import (AdminAccount, AttendanceExcelOnly, AttendanceMonth, AuditLog, Base, Department, Employee,
                        EmployeeServicePeriod, PayrollItem)
import app.payroll_workflow as pw


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as s:
        d = Department(name="D", active=True)
        s.add(d)
        s.flush()
        s.add(Employee(code="E1", full_name="E", department_id=d.id, position="P", hire_date=date(2020, 1, 1),
                       basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        s.commit()
        yield s


def who(role="assistant_manager"):
    return AdminAccount(username="u", password_hash="x", active=True, role=role)


def test_set_clear_audit_and_roles(db):
    eid = db.scalar(select(Employee.id))
    # item 25: finance writes attendance like HR; only unknown roles are refused
    for role in ("viewer",):
        with pytest.raises(eo.ExcelOnlyRefused):
            eo.set_flag(db, actor=who(role), employee_id=eid)
    eo.set_flag(db, actor=who("system_admin"), employee_id=eid, reason="x")
    assert eo.is_flagged(db, eid) and eo.flagged_ids(db) == {eid}
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.set_flag(db, actor=who(), employee_id=eid)
    # Finance cannot set or clear the Excel-only flag: it is the HR manager's and the HR assistant's decision
    # (Mo through Main, 7 Dec 2026). Finance keeps its attendance access; this flag is not part of it.
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.clear_flag(db, actor=who("finance"), employee_id=eid)
    assert eo.is_flagged(db, eid)
    eo.clear_flag(db, actor=who("assistant_manager"), employee_id=eid)
    assert not eo.is_flagged(db, eid)
    actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert actions == ["attendance_excel_only_set", "attendance_excel_only_cleared"]
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.clear_flag(db, actor=who(), employee_id=eid)
    with pytest.raises(eo.ExcelOnlyRefused):
        eo.set_flag(db, actor=who(), employee_id=9999)


def _month(db, start, end, batch):
    db.add(AttendanceMonth(period_start=start, period_end=end, status="approved", created_by="hr",
                           program_import_batch_id=batch, fingerprint_import_batch_id=batch))
    db.flush()


def _item(db, run):
    return db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))


def test_the_flag_is_read_in_the_month_it_was_in_force(db):
    """ATT-1: a flag set in December must not change how November priced, and clearing keeps the history."""
    eid = db.scalar(select(Employee.id))
    eo.set_flag(db, actor=who("assistant_manager"), employee_id=eid, today=date(2026, 12, 9))
    assert eo.flagged_ids(db, date(2026, 11, 1)) == set(), "November priced before the flag existed"
    assert eo.flagged_ids(db, date(2026, 12, 1)) == {eid}
    assert eo.flagged_ids(db, date(2027, 3, 1)) == {eid}, "still in force"
    # A month is read on its last day (Main, 9 Dec 2026): cleared on 20 December, December is a fingerprint month.
    eo.clear_flag(db, actor=who("assistant_manager"), employee_id=eid, today=date(2026, 12, 20))
    assert eo.flagged_ids(db, date(2026, 12, 1)) == set(), "it was off when December ended"
    assert eo.flagged_ids(db, date(2027, 1, 1)) == set(), "and it stays off for January"
    # Cleared on 1 January instead: December was still an Excel month when it ended, January is not.
    eo.set_flag(db, actor=who("assistant_manager"), employee_id=eid, today=date(2026, 12, 5))
    eo.clear_flag(db, actor=who("assistant_manager"), employee_id=eid, today=date(2027, 1, 1))
    assert eo.flagged_ids(db, date(2026, 12, 1)) == {eid}, "it was on when December ended"
    assert eo.flagged_ids(db, date(2027, 1, 1)) == set(), "and off when January ended"


@pytest.mark.usefixtures("after_month_end")
def test_a_change_writes_a_line_on_the_open_month_and_leaves_a_closed_one_alone(db):
    eid = db.scalar(select(Employee.id))
    _month(db, date(2026, 10, 1), date(2026, 10, 31), 1)
    _month(db, date(2026, 11, 1), date(2026, 11, 30), 2)
    db.add(EmployeeServicePeriod(employee_id=eid, start_date=date(2025, 1, 1), end_date=None, start_reason="s"))
    db.flush()
    closed = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    closed.status = "closed"
    db.flush()
    opened = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    eo.set_flag(db, actor=who(), employee_id=eid, today=date(2026, 11, 15))
    db.flush()  # the fixture's session does not autoflush
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "attendance_excel_only_set_open_month")).all()
    assert {row.entity_id for row in rows} == {str(_item(db, opened).id)}
    assert str(_item(db, closed).id) not in {row.entity_id for row in rows}


def test_the_service_leaves_the_commit_to_the_caller(db):
    """The route owns the transaction: a refusal later in the request must be able to take the flag back."""
    eid = db.scalar(select(Employee.id))
    eo.set_flag(db, actor=who(), employee_id=eid, today=date(2026, 12, 9))
    db.rollback()
    assert db.scalar(select(func.count()).select_from(AttendanceExcelOnly)) == 0
