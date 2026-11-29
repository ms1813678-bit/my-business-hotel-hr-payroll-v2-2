"""Item 4 pins for Mo's decided rule (29 Nov, 12:35:02 quoted reply, confirmed 1:06:38) about an employee who leaves with
unpaid advance installments: ALL unpaid parts are deducted in full from the dues; if the dues are less, the rest is recorded as a
debt and the settlement is not finalized until the employee pays it. The dues screens are not built, so these are pins (formerly strict xfail, now passing) at
the payroll level: they assert the decided behaviour, fail today, and flip to XPASS (strict = a failure) the moment the behaviour exists,
so whoever builds it must remove the marker. Synthetic data, SQLite stand-in (payroll_client fixture: employee basic 9000, Oct 2026, 31 days,
one existing Oct installment of 500).
P1 leaver, service ends 20 Oct, advance 900 in three parts (Oct, Nov, Dec 300 each): the October item deducts 500 + 900 = 1400.00 (today 800.00).
P2 same leaver, advance 20000 in four parts of 5000: October deducts all 500 + 20000 = 20500.00 and net pay is 0.00 (today 5500.00: the 500 standing one + only the 5000 part).
P3 a leaver with no item in the run (left in September): the mover must NOT slide his installments to the next month (today it moves or merges them,
   so the debt would slip away month by month): after the mover the Oct installment keeps its month and nothing moved."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.models import (AdvanceInstallment, AdvanceRequest, Employee, EmployeeServicePeriod, PayrollItem)
from app.payroll_workflow import _move_left_out_installments, create_payroll_run
from tests.test_payroll_routes import payroll_client  # noqa: F401



def _advance(db, emp_id, total, parts, months):
    adv = AdvanceRequest(employee_id=emp_id, request_date=date(2026, 8, 18), payroll_month=date(2026, 8, 1), amount=D(total),
                         salary_basis=D("9000"), reason="r", status="paid", created_by="t", paid_by="t",
                         paid_at=datetime.utcnow())
    db.add(adv); db.flush()
    for n, m in enumerate(months, start=1):
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=n, amount=D(parts), payroll_month=m,
                                  scheduled_payment_date=date(m.year, m.month, 5), status="scheduled",
                                  created_at=datetime.utcnow()))
    db.flush()


def _leave_on_20_oct(db, emp_id):
    sp = db.scalars(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == emp_id)).first()
    sp.end_date = date(2026, 10, 20)


def _october_item(db):
    run = create_payroll_run(db, year=2026, month=10, actor="t")
    return db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))


def test_p1_all_unpaid_parts_are_deducted_in_the_leavers_last_month(payroll_client):
    c = payroll_client
    with c.test_session_factory() as db:
        _leave_on_20_oct(db, c.test_employee_id)
        _advance(db, c.test_employee_id, "900", "300", [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)])
        db.commit()
        assert _october_item(db).advance_deduction == D("1400.00")


def test_p2_dues_smaller_than_the_advance_still_deduct_everything_and_net_is_zero(payroll_client):
    c = payroll_client
    with c.test_session_factory() as db:
        _leave_on_20_oct(db, c.test_employee_id)
        _advance(db, c.test_employee_id, "20000", "5000", [date(2026, m, 1) for m in (10, 11, 12)] + [date(2027, 1, 1)])
        db.commit()
        item = _october_item(db)
        assert (item.advance_deduction, item.net_pay) == (D("20500.00"), D("0.00"))


def test_p3_installments_of_a_leaver_without_an_item_do_not_slide_to_the_next_month(payroll_client):
    c = payroll_client
    with c.test_session_factory() as db:
        emp = Employee(code="MY-TEST-PAY-0002", full_name="Synthetic Leaver", department_id=db.get(Employee, c.test_employee_id).department_id,
                       position="p", hire_date=date(2026, 1, 1), status="active", basic_salary=D("4000.00"), daily_hours=D("8"))
        db.add(emp); db.flush()
        db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(2026, 1, 1), end_date=date(2026, 9, 30),
                                     start_reason="synthetic"))
        _advance(db, emp.id, "900", "300", [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)])
        run = create_payroll_run(db, year=2026, month=10, actor="t")
        moved = _move_left_out_installments(db, run, date(2026, 11, 1), "t")
        months = sorted(r.payroll_month for r in db.scalars(select(AdvanceInstallment).join(
            AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id).where(
            AdvanceRequest.employee_id == emp.id)).all())
        assert moved == 0
        assert months == [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)]
