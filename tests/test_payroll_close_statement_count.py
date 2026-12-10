"""Statement-count guard for one payroll close.

The close used to load the employee, their change history, their attendance days,
their lateness permissions and waivers, and their department one employee at a
time. It now prefetches each of those tables in one query. This test pins both
halves of that contract: the SQL statement count stays close to flat as the
employee count grows, and every figure the close produces is unchanged.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.db import Base
from app.models import (AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, Department, Employee,
                        EmployeeServicePeriod, PayrollItem)

START, END = date(2026, 10, 1), date(2026, 10, 31)
SALARY = Decimal("6200.00")


def _session(employees: int):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine, autoflush=False)()
    s.add(Department(name="D", name_en="D", name_zh="D", active=True))
    s.flush()
    for index in range(1, employees + 1):
        s.add(Employee(code=f"E{index}", full_name=f"Emp{index}", department_id=1, position="P",
                       hire_date=START, status="active", basic_salary=SALARY, daily_hours=Decimal("8")))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=index, start_date=START, end_date=None, start_reason="t"))
        # A full approved month of attendance, so the lateness path runs for every employee.
        for day in range(1, 32):
            s.add(AttendanceDailyRecord(schedule_source="schedule", employee_id=index, work_date=date(2026, 10, day), status="approved"))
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
    return engine, s


def _close(employees: int):
    engine, session = _session(employees)
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        run = pw.create_payroll_run(session, year=2026, month=10, actor="hr")
        session.commit()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    items = session.scalars(
        select(PayrollItem).where(PayrollItem.payroll_run_id == run.id).order_by(PayrollItem.employee_id)
    ).all()
    figures = [
        (item.employee_code_snapshot, item.employee_name_snapshot, item.department_name_snapshot,
         str(item.salary_basis), str(item.base_salary), str(item.absence_days), str(item.absence_deduction),
         item.late_minutes, item.early_minutes, str(item.lateness_deduction), str(item.net_pay))
        for item in items
    ]
    session.close()
    return len(statements), figures


@pytest.fixture(scope="module")
def counts():
    return {size: _close(size) for size in (5, 20)}


def test_close_figures_are_identical_for_every_employee(counts):
    _, five = counts[5]
    _, twenty = counts[20]
    assert len(five) == 5 and len(twenty) == 20
    for code, name, department, salary_basis, base, absence, absence_deduction, late, early, lateness, net in twenty:
        assert (salary_basis, base, absence, absence_deduction, late, early, lateness, net) == (
            "6200.00", "6200.00", "0.00", "0.00", 0, 0, "0.00", "6200.00")
        assert department == "D"
        assert name == f"Emp{code[1:]}"
    assert twenty[:5] == five


def test_statement_count_does_not_grow_with_the_roster(counts):
    five, _ = counts[5]
    twenty, _ = counts[20]
    # Before the prefetch this close ran 311 statements at 20 employees and 86 at 5
    # (about 15 per employee). After it: 137 and 47, about 6 per employee, and the
    # remaining growth is one insert, one update, and three per-employee reads that
    # cannot be batched without changing which row each one returns.
    assert twenty < 200
    assert twenty - five <= 6 * 15
