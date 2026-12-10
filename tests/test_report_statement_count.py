"""Statement-count guard for the report pages (item 2: reports N+1 per employee).

The payroll and attendance reports used to look the payroll run up once per
payroll item to find the department snapshot's month, and read each employee's
department row on its own. Both are now one query each, so the statement count
stays flat as the employee count grows and every figure is unchanged.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import report_builder as rb
from app.db import Base
from app.models import (AttendanceDailyRecord, Department, Employee, LeaveRecord, LeaveType, PayrollItem, PayrollRun)

START, END = date(2026, 10, 1), date(2026, 12, 31)
SALARY = Decimal("6200.00")


def _session(employees: int):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    db.add(Department(name="قسم الاستقبال", name_en="Reception", name_zh="前台", active=True))
    db.add(Department(name="قسم الأمن", name_en="Security", name_zh="保安", active=True))
    db.flush()
    for index in range(1, employees + 1):
        db.add(Employee(code=f"MY-{index:04d}", full_name=f"موظف {index}", full_name_latin=f"Emp {index}",
                        department_id=(index % 2) + 1, position="P", hire_date=date(2024, 1, 1),
                        status="active", basic_salary=SALARY, daily_hours=Decimal("8")))
    db.flush()
    leave_type = LeaveType(code="annual", name_ar="سنوية", name_en="Annual", name_zh="年假",
                           is_paid=True, tracks_balance=True, active=True)
    db.add(leave_type)
    db.flush()
    for month in (10, 11, 12):
        period_start, period_end = date(2026, month, 1), date(2026, month, 28)
        run = PayrollRun(period_start=period_start, period_end=period_end, pay_date=period_end,
                         status="closed", created_by="hr")
        db.add(run)
        db.flush()
        for index in range(1, employees + 1):
            db.add(PayrollItem(payroll_run_id=run.id, employee_id=index, employee_code_snapshot=f"MY-{index:04d}",
                               employee_name_snapshot=f"موظف {index}", department_name_snapshot="قسم الاستقبال",
                               position_snapshot="P", salary_basis=SALARY, base_salary=SALARY,
                               daily_hours=Decimal("8"), absence_days=Decimal("1"), absence_deduction=Decimal("206.67"),
                               net_pay=Decimal("5993.33")))
            for day in range(1, 29):
                db.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=index, work_date=date(2026, month, day),
                                             status="approved", worked_minutes=480))
        db.add(LeaveRecord(employee_id=1 + (month % employees), leave_type_id=leave_type.id,
                           start_date=period_start, end_date=date(2026, month, 5), calendar_days=5,
                           charged_days=Decimal("5"), reason="synthetic", status="confirmed", created_by="hr"))
    db.commit()
    return engine, db


def _count(engine, build):
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        result = build()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return len(statements), result


def _attendance(db):
    return rb.build_report(db, rb.ReportSelection(report_type=rb.REPORT_TYPE_ATTENDANCE, period_choice="custom",
                                                  start_date=START, end_date=END, employee_status="all"))


def _payroll(db):
    return rb.build_report(db, rb.ReportSelection(report_type=rb.REPORT_TYPE_PAYROLL, period_choice="custom",
                                                  start_date=START, end_date=END, employee_status="all"))


def _monthly(db):
    return rb.build_monthly_pdf(db, date(2026, 12, 1), set(rb.MONTHLY_ALL_OPTIONS))


def _figures(result):
    return [
        (group["department"], tuple(
            (row.get("emp_code"), str(row.get("pay_basic")), str(row.get("pay_net")), row.get("att_present"))
            for row in group["rows"]
        ))
        for group in result.groups
    ]


@pytest.mark.parametrize("build", [_attendance, _payroll], ids=["attendance", "payroll"])
def test_report_statement_count_is_flat_in_the_employee_count(build):
    engine_small, small = _session(3)
    engine_large, large = _session(12)
    try:
        small_count, small_result = _count(engine_small, lambda: build(small))
        large_count, large_result = _count(engine_large, lambda: build(large))
        # Flat: four times the employees costs no extra statements. The small
        # allowance covers a shorter IN list, not a per-employee query.
        assert large_count - small_count <= 2, (small_count, large_count)
        assert large_result.employee_count == 12 and small_result.employee_count == 3
        # Same figures per employee: the numbers did not move with the query change.
        assert _figures(large_result)[0][1][:3] == _figures(small_result)[0][1]
    finally:
        small.close()
        large.close()


def test_monthly_pdf_statement_count_is_flat_in_the_employee_count():
    engine_small, small = _session(3)
    engine_large, large = _session(12)
    try:
        small_count, small_pdf = _count(engine_small, lambda: _monthly(small))
        large_count, large_pdf = _count(engine_large, lambda: _monthly(large))
        assert large_count - small_count <= 2, (small_count, large_count)
        assert small_pdf[:4] == b"%PDF" and large_pdf[:4] == b"%PDF"
    finally:
        small.close()
        large.close()


def test_grouping_keeps_the_department_saved_on_the_latest_run_in_the_period():
    """The one-query lookup must still pick the newest run's snapshot, not the first item's."""
    engine, db = _session(2)
    try:
        newest = db.query(PayrollRun).order_by(PayrollRun.period_start.desc()).first()
        item = db.query(PayrollItem).filter_by(payroll_run_id=newest.id, employee_id=1).one()
        item.department_name_snapshot = "قسم الأمن"   # transferred before the last month of the period
        db.commit()
        groups = {group["department"]: [row["emp_code"] for row in group["rows"]] for group in _payroll(db).groups}
        assert "MY-0001" in groups["قسم الأمن"]
        assert "MY-0001" not in groups.get("قسم الاستقبال", [])
    finally:
        db.close()
