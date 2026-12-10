"""The payslip describes the employee as they are when the money is approved, then never changes again.

Money already followed a change made mid-month: a basic salary change is split by date. The sheet did not: an employee
promoted on the 15th, in a run drafted on the 5th and approved on the 30th, was handed a payslip carrying the old title,
and a move between departments printed the old department. Main's decision of 10 Dec 2026 (a technical decision, no
owner decision covers it): position and department follow the employee up to the approval and are frozen by it, because
the approval is the moment of payment and the sheet is its record.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.db import Base
from app.models import (AttendanceImportBatch, AttendanceMonth, Department, Employee, EmployeeServicePeriod,
                        PayrollItem)

START, END = date(2026, 10, 1), date(2026, 10, 31)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as s:
        s.add(Department(name="الأمن", name_en="Security", name_zh="安保", active=True))
        s.flush()
        s.add(Department(name="الاستقبال", name_en="Reception", name_zh="前台", active=True))
        s.flush()
        s.add(Employee(code="MY-0014", full_name="Emp", department_id=1, position="Security Guard",
                       position_en="Security Guard", hire_date=date(2026, 10, 1), status="active",
                       basic_salary=Decimal("6200.00"), daily_hours=Decimal("8")))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2026, 10, 1), end_date=None, start_reason="t"))
        batches = []
        for kind in ("program_report", "fingerprint"):
            batch = AttendanceImportBatch(source_type=kind, period_start=START, period_end=END, original_filename=kind,
                                          file_sha256=("a" if kind == "fingerprint" else "b") * 64, uploaded_by="t",
                                          status="approved", row_count=1, issue_count=0)
            s.add(batch)
            batches.append(batch)
        s.flush()
        s.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
                              fingerprint_import_batch_id=batches[1].id, status="approved", created_by="t",
                              approved_by="t", approved_at=datetime.utcnow(), approval_reason="t"))
        s.commit()
        yield s


def _item(db) -> PayrollItem:
    return db.scalar(select(PayrollItem).order_by(PayrollItem.id))


def _promote(db, *, position="Night Security Supervisor", department_id=1):
    employee = db.get(Employee, 1)
    employee.position = position
    employee.position_en = position
    employee.position_zh = None
    employee.department_id = department_id
    db.commit()


def test_a_draft_run_takes_the_current_title_and_department_at_approval(db):
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    item = _item(db)
    assert item.position_snapshot == "Security Guard" and item.department_name_snapshot == "الأمن"

    _promote(db)
    pw.approve_payroll_run(db, run, "hr", today=date(2026, 11, 1))
    db.commit()  # the route commits after the approval; refresh would otherwise drop the pending row changes
    db.refresh(item)

    assert run.status == "approved"
    assert item.position_snapshot == "Night Security Supervisor"
    assert item.position_en_snapshot == "Night Security Supervisor"


def test_a_move_between_departments_reaches_the_sheet_too(db):
    """The same refresh carries the department. Driven through the helper rather than the approval, because approving a
    month needs a department workbook file for every department that has staff in it, which is a separate rule."""
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    item = _item(db)
    assert item.department_name_snapshot == "الأمن"

    _promote(db, department_id=2)
    assert pw.refresh_identity_snapshots(db, run, actor="hr") == ["MY-0014"]
    db.commit()
    db.refresh(item)
    assert item.department_name_snapshot == "الاستقبال"
    assert item.department_name_en_snapshot == "Reception"
    assert item.department_name_zh_snapshot == "前台"


def test_an_approved_run_keeps_the_title_it_was_approved_with(db):
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    pw.approve_payroll_run(db, run, "hr", today=date(2026, 11, 1))
    item = _item(db)
    frozen = (item.position_snapshot, item.position_en_snapshot, item.department_name_snapshot,
              item.department_name_en_snapshot, item.department_name_zh_snapshot)
    assert frozen[0] == "Security Guard"

    _promote(db)
    db.refresh(item)
    assert (item.position_snapshot, item.position_en_snapshot, item.department_name_snapshot,
            item.department_name_en_snapshot, item.department_name_zh_snapshot) == frozen


def test_the_change_is_recorded_when_the_approval_makes_it(db):
    from app.models import AuditLog

    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    _promote(db)
    pw.approve_payroll_run(db, run, "hr", today=date(2026, 11, 1))
    db.commit()
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "payroll_item_identity_refreshed")).all()
    assert len(rows) == 1
    assert "Security Guard" in rows[0].old_value and "Night Security Supervisor" in rows[0].new_value
