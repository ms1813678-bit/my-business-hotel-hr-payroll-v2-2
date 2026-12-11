"""The month summary closes, and its net is the register's net and the payslips' net (item 4, 11 Dec 2026).

The summary used to compute `allowances = earnings - base`, both printed totals, so the subtraction absorbed each row's
whole-pound rounding: it printed allowances 452 where the details sheet prints 450 and then did not close (19,900 + 452
= 20,352 against a printed net of 20,351). Allowances is now the printed sum of the printed allowance figures, the
rounding has its own visible line, and the printed lines read across.

The figures are compared against the register's own net column and the payslip's stored net - two independent
functions - and never against a gap derived from the net, which would make the closing assertion true by construction.
Two months are measured, and the rounding does not cancel: two rows of 6,000.60 print 6,001 each, so the month's base
is 12,002 and not the exact sum rounded once (12,001).
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import payroll_register, payslip
from app import report_builder as r
from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.print_amounts import printed_pounds

OCT = (date(2026, 10, 1), date(2026, 10, 31))
SEP = (date(2026, 9, 1), date(2026, 9, 30))


@pytest.fixture
def months():
    """Two approved months of two employees each; September carries a deduction with piastres on one row."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        department = Department(name="قسم أ", active=True)
        db.add(department)
        db.flush()
        first = Employee(code="MY-S1", full_name="موظف أول", department_id=department.id, position="أمن",
                         hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("6000.60"),
                         daily_hours=Decimal(8))
        second = Employee(code="MY-S2", full_name="موظف ثاني", department_id=department.id, position="استقبال",
                          hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("6000.60"),
                          daily_hours=Decimal(8))
        db.add_all([first, second])
        db.flush()
        for start, end, pay_date in ((*OCT, date(2026, 11, 1)), (*SEP, date(2026, 10, 1))):
            run = PayrollRun(period_start=start, period_end=end, pay_date=pay_date, status="approved",
                             created_by="test")
            db.add(run)
            db.flush()
            for employee in (first, second):
                deduction = Decimal("100.30") if (employee is second and start.month == 9) else Decimal(0)
                bonus = Decimal("100.60")
                db.add(PayrollItem(
                    payroll_run_id=run.id, employee_id=employee.id,
                    employee_name_snapshot=employee.full_name, employee_code_snapshot=employee.code,
                    department_name_snapshot="قسم أ", position_snapshot=employee.position,
                    salary_basis=Decimal("6000.60"), base_salary=Decimal("6000.60"), daily_hours=Decimal(8),
                    attendance_bonus=bonus, other_deductions=deduction,
                    net_pay=Decimal("6000.60") + bonus - deduction,
                ))
        db.commit()
        yield db


def _items(db, start, end):
    runs = db.query(PayrollRun).filter(PayrollRun.status.in_(("approved", "closed")),
                                       PayrollRun.period_start <= end, PayrollRun.period_end >= start).all()
    return [item for run in runs for item in db.query(PayrollItem).filter(PayrollItem.payroll_run_id == run.id)]


@pytest.mark.parametrize("column,period", [("current", OCT), ("previous", SEP)])
def test_the_printed_lines_read_across_to_the_net(months, column, period):
    totals = r._payroll_month_summary(months, *OCT)[column]
    assert (totals["base"] + totals["allowances"] - totals["deductions"] - totals["advances"]
            + totals["carried"] + totals["gap"]) == totals["net"], totals


@pytest.mark.parametrize("column,period", [("current", OCT), ("previous", SEP)])
def test_the_summary_net_is_the_register_net_and_the_payslip_net(months, column, period):
    totals = r._payroll_month_summary(months, *OCT)[column]
    items = _items(months, *period)
    register_net = sum((printed_pounds(payroll_register._net_column(item)) for item in items), Decimal(0))
    payslip_net = sum((printed_pounds(payslip._stored_net(item)) for item in items), Decimal(0))
    assert totals["net"] == register_net == payslip_net


def test_the_rounding_does_not_cancel_so_the_old_subtraction_could_not_close(months):
    """Two rows of 6,000.60 print 6,001 each: the month's base is 12,002, not the exact sum rounded once (12,001)."""
    current = r._payroll_month_summary(months, *OCT)["current"]
    assert current["base"] == Decimal(12002)
    # Each employee's 100.60 prints as 101, so the allowance line is 202. Subtracting printed base from printed
    # earnings gave 200 here, which is the defect this file exists for.
    assert current["allowances"] == Decimal(202)
    # Each row prints 6,001 + 101 = 6,102 against a printed net of 6,101, so the month carries -2 of rounding.
    assert current["gap"] == Decimal(-2)
    previous = r._payroll_month_summary(months, *OCT)["previous"]
    assert previous["deductions"] == Decimal(100)
    assert previous["gap"] == Decimal(-2), "September's rows round the same way, with the deduction on top"


def test_the_summary_allowances_are_the_details_sheet_allowances(months):
    """The same month, printed twice: the summary's allowance line and the detailed rows' allowance cells agree."""
    summary = r._payroll_month_summary(months, *OCT)["current"]
    report = r.build_report(months, r.ReportSelection(
        report_type=r.REPORT_TYPE_PAYROLL, start_date=OCT[0], end_date=OCT[1], period_choice="custom",
        approved_only=True))
    rows = [row for group in report.groups for row in group["rows"]]
    assert sum((row["pay_allowances"] for row in rows), Decimal(0)) == summary["allowances"]
    assert sum((row["pay_net"] for row in rows), Decimal(0)) == summary["net"]


def test_a_month_whose_lines_do_not_add_up_is_refused_not_printed(months):
    """A stored net changed without its own lines is not rounding; the summary refuses it like the details sheet does."""
    item = months.query(PayrollItem).join(PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id).filter(
        PayrollRun.period_start == OCT[0], PayrollItem.employee_id == 1).one()
    item.net_pay = Decimal(5000)
    months.commit()
    with pytest.raises(r.ReportBreakdownDoesNotAddUp) as refusal:
        r._payroll_month_summary(months, *OCT)
    assert "whole-pound rounding explains at most" in str(refusal.value)
