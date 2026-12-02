"""End to end: a payroll run takes absence days from the U register, weight 2 counts double, service days bound it."""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.db import Base
from app.models import (AbsenceDayWeight, AttendanceImportBatch, AttendanceMonth, Department, Employee,
                        EmployeeServicePeriod, LeaveRegisterEntry, PayrollItem)

START, END = date(2026, 10, 1), date(2026, 10, 31)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as s:
        s.add(Department(name="D", active=True))
        s.flush()
        s.add(Employee(code="E1", full_name="Emp", department_id=1, position="P", hire_date=date(2026, 10, 10),
                       status="active", basic_salary=Decimal("6200.00"), daily_hours=Decimal("8")))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2026, 10, 10), end_date=None, start_reason="t"))
        batches = []
        for kind in ("program_report", "fingerprint"):
            b = AttendanceImportBatch(source_type=kind, period_start=START, period_end=END, original_filename=kind,
                                      file_sha256=("a" if kind == "fingerprint" else "b") * 64, uploaded_by="t",
                                      status="approved", row_count=1, issue_count=0)
            s.add(b)
            batches.append(b)
        s.flush()
        s.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
                              fingerprint_import_batch_id=batches[1].id, status="approved", created_by="t",
                              approved_by="t", approved_at=datetime.utcnow(), approval_reason="t"))
        s.commit()
        yield s


def _u(db, *days):
    for d in days:
        db.add(LeaveRegisterEntry(employee_id=1, work_date=date(2026, 10, d), code="U", source="t", recorded_by="t"))
    db.commit()


def test_run_deducts_u_days_with_weight_and_ignores_days_before_hire(db):
    _u(db, 3, 12, 13)                      # the 3rd is before hire (10th): not counted
    db.add(AbsenceDayWeight(employee_id=1, work_date=date(2026, 10, 13), weight=2, set_by="hr"))
    db.commit()
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    assert item.absence_days == Decimal("3")                       # 12th = 1, 13th = 2
    # base = 6200 x 22 active days / 31 = 4400; deduction = 6200 / 31 x 3 = 600
    assert item.absence_deduction == Decimal("600.00")


def test_run_without_u_days_has_no_absence(db):
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    assert item.absence_days == Decimal("0") and item.absence_deduction == Decimal("0.00")
