"""The 9-event cancel scales with the days the employee was employed in the month (Mo, 4 Dec 2026).

A month worked in full keeps 9. A month the employee worked only partly scales the threshold by the days
actually employed against the days in the month, so a leaver or a mid-month joiner is judged on the same
rate per worked day instead of on a full month's count.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.db import Base
from app.lateness_rules import proportional_cancel_threshold
from app.models import (AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, Department, Employee,
                        EmployeeServicePeriod, PayrollItem)
from app.payroll_math import hourly_rate, money

START, END = date(2026, 10, 1), date(2026, 10, 31)
SALARY = Decimal("6200.00")


def _expected(minutes: int) -> Decimal:
    return money(hourly_rate(SALARY, Decimal("8")) * Decimal(minutes) / Decimal(60))


def _session(employees):
    """employees: (code, first employed day in October, number of 5-minute lates from that day)."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    department = Department(name="D", name_en="D", name_zh="D", active=True)
    db.add(department)
    db.flush()
    for code, first_day, lates in employees:
        employee = Employee(code=code, full_name=code, department_id=department.id, position="P",
                            hire_date=date(2026, 10, first_day), status="active",
                            basic_salary=SALARY, daily_hours=Decimal("8"))
        db.add(employee)
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2026, 10, first_day),
                                     end_date=None, start_reason="t"))
        for day in range(first_day, first_day + lates):
            db.add(AttendanceDailyRecord(
                employee_id=employee.id, work_date=date(2026, 10, day), status="approved",
                scheduled_start_at=datetime(2026, 10, day, 8, 0), scheduled_end_at=datetime(2026, 10, day, 16, 0),
                first_clock_in=datetime(2026, 10, day, 8, 5), last_clock_out=datetime(2026, 10, day, 16, 0),
            ))
    batches = []
    for kind in ("program_report", "fingerprint"):
        batch = AttendanceImportBatch(source_type=kind, period_start=START, period_end=END, original_filename=kind,
                                      file_sha256=("a" if kind == "fingerprint" else "b") * 64, uploaded_by="t",
                                      status="approved", row_count=1, issue_count=0)
        db.add(batch)
        batches.append(batch)
    db.flush()
    db.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
                           fingerprint_import_batch_id=batches[1].id, status="approved", created_by="t",
                           approved_by="t", approved_at=datetime.utcnow(), approval_reason="t"))
    db.commit()
    return engine, db


@pytest.fixture()
def items():
    engine, db = _session([("FULL8", 1, 8), ("NINE", 1, 9), ("HALF4", 16, 4), ("HALF5", 16, 5)])
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    db.commit()
    by_code = {i.employee_code_snapshot: i for i in db.scalars(
        select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).all()}
    yield db, run, by_code
    db.close()
    engine.dispose()


def test_the_threshold_scales_with_the_days_employed(items):
    assert proportional_cancel_threshold(31, 31) == 9    # a full month keeps 9
    assert proportional_cancel_threshold(30, 30) == 9
    assert proportional_cancel_threshold(16, 31) == 5    # ceil(9 x 16 / 31) = ceil(4.65)
    assert proportional_cancel_threshold(15, 31) == 5    # ceil(4.35)
    assert proportional_cancel_threshold(1, 31) == 1     # one day employed never cancels on zero events
    with pytest.raises(ValueError):
        proportional_cancel_threshold(0, 31)


def test_a_full_month_still_cancels_only_at_nine(items):
    _db, _run, by_code = items
    # Eight counted lates: no cancel. The seventh and eighth are past the six tolerated slots, so they cost
    # 2 x 5 minutes and nothing else is deducted.
    assert by_code["FULL8"].late_minutes == 40
    assert by_code["FULL8"].lateness_deduction == _expected(10)
    assert by_code["NINE"].late_minutes == 45
    assert by_code["NINE"].lateness_deduction == _expected(45)     # cancelled: every late deducted


def test_a_partial_month_is_judged_on_its_scaled_threshold(items):
    _db, _run, by_code = items
    assert by_code["HALF4"].lateness_deduction == Decimal("0.00")  # 4 of the scaled 5: no cancel
    assert by_code["HALF5"].lateness_deduction == _expected(25)    # 5 of 5: cancelled


def test_the_scaling_is_what_changes_the_outcome(items):
    """The same five lates in a 16-day month cancel; under the unscaled full-month threshold they would not."""
    from app.lateness_rules import LATE, LatenessEvent, evaluate_month
    events = [LatenessEvent(date(2026, 10, day), LATE, 5) for day in range(16, 21)]
    assert evaluate_month(events, SALARY, Decimal("8"), cancel_at=9).cancelled is False
    assert evaluate_month(events, SALARY, Decimal("8"), cancel_at=5).cancelled is True
    assert evaluate_month(events, SALARY, Decimal("8"), cancel_at=6).cancelled is False   # one above the boundary
