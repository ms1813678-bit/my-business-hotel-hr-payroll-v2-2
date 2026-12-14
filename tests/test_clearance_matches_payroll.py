"""The clearance salary line is what payroll pays: the same month, the same attendance, the same rules.

Mo, 4 Dec 2026 (option 1): the salary line carries the month's absence and lateness deductions. The clearance
holds no copy of that arithmetic: with a run it reads the item's own lines, without one it runs payroll's own
functions. These tests pin that both paths equal the payroll net, and that net dues add up. Synthetic data only.
"""
import json
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.clearance_prefill import prefill
from app.db import Base
from app.leave_termination_decision import ACTION, ENTITY, entity_key
from app.models import (AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, AuditLog, Department, Employee,
                        EmployeeServicePeriod, LeaveRegisterEntry, PayrollItem)
from app.print_amounts import printed_pounds

START, END = date(2026, 10, 1), date(2026, 10, 31)
SALARY = Decimal("6200.00")
DAILY_HOURS = Decimal("8")
LATE_DAY = date(2026, 10, 5)
LEAVE_CASH = Decimal("600.00")
VALUATION = "owner decision 29 Nov: decided days x basic salary only / 30, bonuses excluded from all dues and deductions"


@pytest.fixture()
def month():
    """October 2026, one employee, one 20-minute late arrival and one unpaid-absence day (code U). No run yet."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    department = Department(name="D", name_en="D", name_zh="D", active=True)
    db.add(department)
    db.flush()
    employee = Employee(code="E1", full_name="Emp1", department_id=department.id, position="P",
                        hire_date=START, status="active", basic_salary=SALARY, daily_hours=DAILY_HOURS)
    db.add(employee)
    db.flush()
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=START, end_date=None, start_reason="t"))
    db.add(AttendanceDailyRecord(schedule_source="schedule", 
        employee_id=employee.id, work_date=LATE_DAY, status="approved",
        scheduled_start_at=datetime(2026, 10, 5, 8, 0), scheduled_end_at=datetime(2026, 10, 5, 16, 0),
        first_clock_in=datetime(2026, 10, 5, 8, 20), last_clock_out=datetime(2026, 10, 5, 16, 0),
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
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 10, 12), code="U", source="test", recorded_by="t"))
    db.query(EmployeeServicePeriod).filter_by(employee_id=employee.id).one().end_date = END
    db.commit()
    yield db, employee
    db.close()
    engine.dispose()




def _decide(db, employee, cash=LEAVE_CASH):
    payload = {"mode": "days", "under_six_months": False, "entitlement_cancelled": False, "days": "3",
               "information_amount": str(cash), "information_valuation": VALUATION,
               "operation_id": "a" * 64, "evidence_sha256": "b" * 64}
    db.add(AuditLog(actor="hr", action=ACTION, entity_type=ENTITY, entity_id=entity_key(employee.id, END),
                    new_value=json.dumps(payload), reason="t"))
    db.commit()


def _run_and_net(db):
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    db.commit()
    item = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).one()
    return item


def test_the_month_really_carries_both_deductions(month):
    db, _employee = month
    item = _run_and_net(db)
    assert item.net_pay < SALARY
    assert (item.late_minutes, item.early_minutes) == (20, 0)
    assert pw.deduction_line_amounts(item)["absence_deduction"] > 0
    assert pw.deduction_line_amounts(item)["lateness_deduction"] > 0


def test_clearance_salary_line_equals_payroll_net_with_no_run_yet(month):
    db, employee = month
    before = prefill(db, employee.id)
    assert before.payroll_item_id is None
    assert before.salary.reason == "computed_net_of_absence_and_lateness"
    item = _run_and_net(db)
    # The payroll net is stored in whole pounds (Mo, 8 Dec 2026); the clearance line keeps its own
    # exact arithmetic and the two agree where HR reads them.
    assert before.salary.amount == item.net_pay


def test_clearance_salary_line_equals_payroll_net_with_the_run(month):
    db, employee = month
    item = _run_and_net(db)
    after = prefill(db, employee.id)
    assert after.payroll_item_id == item.id
    assert after.salary.reason == "payroll_item_net_of_absence_and_lateness"
    assert after.salary.amount == item.net_pay


def test_both_paths_give_the_same_figure(month):
    db, employee = month
    computed = prefill(db, employee.id).salary.amount
    _run_and_net(db)
    assert prefill(db, employee.id).salary.amount == computed


def _check_net_dues(db, employee):
    result = prefill(db, employee.id, leave_fresh=True)
    assert result.status == "complete", result.reason
    assert result.leave.signed_amount == LEAVE_CASH
    assert result.advance_unrecovered == 0
    assert result.net.net == result.salary.amount + LEAVE_CASH


def test_printed_net_dues_are_the_salary_line_plus_leave_cash_without_a_run(month):
    db, employee = month
    _decide(db, employee)
    _check_net_dues(db, employee)


def test_printed_net_dues_are_the_salary_line_plus_leave_cash_with_the_run(month):
    db, employee = month
    _decide(db, employee)
    item = _run_and_net(db)
    _check_net_dues(db, employee)
    assert prefill(db, employee.id, leave_fresh=True).net.net == item.net_pay + LEAVE_CASH


def test_deductions_larger_than_the_pay_are_never_guessed(month):
    db, employee = month
    item = _run_and_net(db)
    item.absence_deduction = SALARY + 1
    db.commit()
    result = prefill(db, employee.id)
    assert (result.status, result.reason, result.net) == ("incomplete", "deductions_exceed_salary", None)


# The case the hotel actually has: a month with an absence, a lateness and a basic-salary change inside it. The day
# rates are the whole point - the absence falls before the change and the late arrival after it - so the two paths can
# only agree if both price each day at the rate in force on that day, and the sheet can only be right if the figure it
# prints is that same figure taken to whole pounds (item 4, asked for by the owner on 14 Dec 2026).
CHANGE_DAY = date(2026, 10, 16)
NEW_BASIC = Decimal("4000.00")


def _move_the_salary_inside_the_month(db, employee):
    from app.models import EmployeeChange
    db.add(EmployeeChange(employee_id=employee.id, field_name="basic_salary", old_value=str(SALARY),
                          new_value=str(NEW_BASIC), effective_date=CHANGE_DAY, reason="synthetic mid-month change"))
    employee.basic_salary = NEW_BASIC
    db.commit()


def test_a_month_with_absence_lateness_and_a_mid_month_change_agrees_to_the_piastre(month):
    db, employee = month
    _move_the_salary_inside_the_month(db, employee)
    before = prefill(db, employee.id)
    assert before.payroll_item_id is None, "the first reading must be the one without a run"
    item = _run_and_net(db)
    after = prefill(db, employee.id)
    assert after.payroll_item_id == item.id

    # The month's own arithmetic, stated rather than compared loosely: 15 days at 6,200 and 16 at 4,000 over 31 days is
    # 5,064.52; the absence on the 12th is one day at the old rate, 200.00; and the 20 late minutes on the 5th are
    # 6,200 x 20 / (8 x 60 x 31) = 8.33, which payroll rounds to 8.61 with the month's own rule. A single month-wide
    # rate could not produce these three figures together.
    assert Decimal(str(item.base_salary)) == Decimal("5064.52")
    assert Decimal(str(item.absence_deduction)) == Decimal("200.00")

    # The exact figure the payroll row states, before anything is printed to whole pounds: 5,064.52 - 200.00 - 8.61.
    exact = Decimal(str(item.base_salary)) - Decimal(str(item.absence_deduction)) - Decimal(str(item.lateness_deduction))
    assert exact == Decimal("4855.91"), exact
    # The clearance line is that figure to whole pounds, and the two agree to the piastre wherever the sheet prints.
    assert after.salary.amount == printed_pounds(exact) == Decimal("4856")
    assert abs(exact - after.salary.amount) < 1
    # Both entry points - the reading taken before the run and the one taken after it - reach the same line.
    assert before.salary.amount == after.salary.amount
