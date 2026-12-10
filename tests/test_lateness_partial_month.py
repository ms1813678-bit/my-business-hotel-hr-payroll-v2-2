"""The 9-event cancel and the six tolerated lates both scale with the days employed (Mo, 4 Dec 2026).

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
from app.lateness_rules import month_lateness_limits, proportional_cancel_threshold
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
            db.add(AttendanceDailyRecord(schedule_source="schedule", 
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
    engine, db = _session([("FULL8", 1, 8), ("NINE", 1, 9), ("HALF3", 16, 3), ("HALF4", 16, 4),
                           ("HALF5", 16, 5), ("SOLO1", 1, 1)])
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
    assert proportional_cancel_threshold(16, 31) == 4    # floor(9 x 16 / 31) = floor(4.65)
    assert proportional_cancel_threshold(15, 31) == 4    # floor(4.35)
    assert proportional_cancel_threshold(1, 31) == 1     # one day employed never cancels on zero events
    assert proportional_cancel_threshold(0, 31) == 1     # no employed day takes the floor, not a full month's 9
    with pytest.raises(ValueError):
        proportional_cancel_threshold(-1, 31)


def test_the_tolerated_allowance_scales_with_the_same_rule():
    assert month_lateness_limits(31, 31) == (9, 6)
    assert month_lateness_limits(15, 31) == (4, 2)      # floor(6 x 15 / 31) = floor(2.90)
    assert month_lateness_limits(16, 31) == (4, 3)      # floor(3.10)
    assert month_lateness_limits(1, 31) == (1, 1)       # the floor of 1
    assert month_lateness_limits(0, 31) == (1, 1)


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
    assert by_code["HALF3"].lateness_deduction == Decimal("0.00")  # 3 of the scaled 3 tolerated: no cancel
    assert by_code["HALF4"].lateness_deduction == _expected(20)    # 4 of 4: cancelled, every late deducted
    assert by_code["HALF5"].lateness_deduction == _expected(25)    # 5 of 4: cancelled


def test_the_scaling_is_what_changes_the_outcome(items):
    """The same five lates in a 16-day month cancel; under the unscaled full-month threshold they would not."""
    from app.lateness_rules import LATE, LatenessEvent, evaluate_month
    events = [LatenessEvent(date(2026, 10, day), LATE, 5) for day in range(16, 21)]
    assert evaluate_month(events, SALARY, Decimal("8"), cancel_at=9, tolerated_limit=6).cancelled is False
    assert evaluate_month(events, SALARY, Decimal("8"), cancel_at=4, tolerated_limit=3).cancelled is True
    assert evaluate_month(events, SALARY, Decimal("8"), cancel_at=5, tolerated_limit=3).cancelled is True


def test_a_partial_month_uses_its_scaled_allowance(items):
    """Fifteen of 31 days allows 2 tolerated lates and cancels at 4, so the rate never exceeds a full month's."""
    from app.lateness_rules import LATE, LatenessEvent, evaluate_month
    cancel_at, tolerated_limit = month_lateness_limits(15, 31)
    three = [LatenessEvent(date(2026, 10, day), LATE, 5) for day in range(16, 19)]
    four = three + [LatenessEvent(date(2026, 10, 19), LATE, 5)]
    r3 = evaluate_month(three, SALARY, Decimal("8"), cancel_at=cancel_at, tolerated_limit=tolerated_limit)
    assert r3.cancelled is False and r3.counted_events == 3 and r3.deducted_minutes == 5
    r4 = evaluate_month(four, SALARY, Decimal("8"), cancel_at=cancel_at, tolerated_limit=tolerated_limit)
    assert r4.cancelled is True and r4.deducted_minutes == 20
    # A full month at a lower rate (8 lates in 31 days is 0.258 a day, the half month's 4 is 0.267) holds.
    eight = [LatenessEvent(date(2026, 10, day), LATE, 5) for day in range(1, 9)]
    r8 = evaluate_month(eight, SALARY, Decimal("8"), cancel_at=9, tolerated_limit=6)
    assert r8.cancelled is False and r8.deducted_minutes == 10


def test_the_create_and_refresh_paths_take_the_month_figures_from_one_function(monkeypatch):
    """Grok Low: the close and the pre-approval re-run must not compute the threshold separately."""
    engine, db = _session([("ONE", 1, 1)])
    calls = []
    real = pw.month_lateness_limits

    def recorder(employed_days, days_in_month):
        calls.append((employed_days, days_in_month))
        return real(employed_days, days_in_month)

    monkeypatch.setattr(pw, "month_lateness_limits", recorder)
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    db.commit()
    assert calls == [(31, 31)]                      # the create path
    calls.clear()
    item = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).one()
    pw._refresh_item_lateness(db, [item], run)       # the re-run path
    assert calls == [(31, 31)]
    db.close()
    engine.dispose()


def test_the_refresh_path_with_no_employed_days_uses_the_floor(items):
    """Grok Low: zero employed days gives the floor of 1, not the full-month 9 a single late would sit under."""
    db, run, by_code = items
    item = by_code["SOLO1"]
    period = db.scalars(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == item.employee_id)).one()
    period.start_date = date(2026, 11, 1)            # nothing employed inside October any more
    db.flush()
    pw._refresh_item_lateness(db, [item], run)
    assert item.late_minutes == 5
    assert item.lateness_deduction == _expected(5)   # one late reaches the floor of 1 and cancels the month
