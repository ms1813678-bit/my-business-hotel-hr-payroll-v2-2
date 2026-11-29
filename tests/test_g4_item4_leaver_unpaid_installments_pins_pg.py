"""Item 4: the leaver pins of test_g4_item4_leaver_unpaid_installments_pins, run on real PostgreSQL through the HTTP run creation.
Same decided rule (Mo, 29 Nov 12:35:02 quoted reply, confirmed 1:06:38): all unpaid parts are deducted in full from the dues.
Formerly strict xfail; now passing. pgapp seed: October 2026 already has a 1000.00 advance installment, basic 6000.
PG1 service ends 20 Oct, advance 900 in three parts: October deducts 1000 + 900 = 1900.00 (today 1300.00).
PG2 advance 20000 in four parts of 5000: October deducts 1000 + 20000 = 21000.00 and net 0.00 (today 6000.00 of installments: 1000 + 5000).
PG3 a leaver with no item: the mover keeps his installments in their months (today it moves one)."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run  # noqa: F401
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def _advance(db, emp_id, total, parts, months):
    from app.models import AdvanceInstallment, AdvanceRequest
    now = datetime.utcnow()
    adv = AdvanceRequest(employee_id=emp_id, request_date=date(2026, 8, 18), payroll_month=date(2026, 8, 1), amount=D(total),
                         salary_basis=D("6000"), reason="r", status="paid", created_by="pg-admin", paid_by="pg-admin", paid_at=now)
    db.add(adv); db.flush()
    for n, m in enumerate(months, start=1):
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=n, amount=D(parts), payroll_month=m,
                                  scheduled_payment_date=date(m.year, m.month, 5), status="scheduled", created_at=now))
    db.flush()


def _setup(c, total, parts, months):
    from app.models import Employee, EmployeeServicePeriod
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        sp = db.scalars(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == emp)).first()
        sp.end_date = date(2026, 10, 20)
        _advance(db, emp, total, parts, months)
        db.commit()


def _item(c):
    from app.models import PayrollItem
    run_id, _ = _run(c, 2026, 10)
    with c.factory() as db:
        return db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))


def test_pg1_all_unpaid_parts_deducted_in_last_month(pgapp):
    c = pgapp; _login(c)
    _setup(c, "900", "300", [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)])
    assert _item(c).advance_deduction == D("1900.00")


def test_pg2_shortfall_still_deducts_everything_net_zero(pgapp):
    c = pgapp; _login(c)
    _setup(c, "20000", "5000", [date(2026, m, 1) for m in (10, 11, 12)] + [date(2027, 1, 1)])
    item = _item(c)
    assert (item.advance_deduction, item.net_pay) == (D("21000.00"), D("0.00"))


def test_pg3_mover_does_not_slide_a_leavers_installments(pgapp):
    from app.models import AdvanceInstallment, AdvanceRequest, Employee, EmployeeServicePeriod, PayrollRun
    from app.payroll_workflow import _move_left_out_installments
    c = pgapp; _login(c)
    run_id, _ = _run(c, 2026, 10)
    with c.factory() as db:
        dep = db.scalar(select(Employee)).department_id
        emp = Employee(code="MY-PG-LEAVER", full_name="PG Leaver", department_id=dep, position="p",
                       hire_date=date(2026, 1, 1), status="active", basic_salary=D("4000.00"), daily_hours=D("8"))
        db.add(emp); db.flush()
        db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(2026, 1, 1), end_date=date(2026, 9, 30),
                                     start_reason="synthetic"))
        _advance(db, emp.id, "900", "300", [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)])
        moved = _move_left_out_installments(db, db.get(PayrollRun, run_id), date(2026, 11, 1), "t")
        months = sorted(r.payroll_month for r in db.scalars(select(AdvanceInstallment).join(
            AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id).where(
            AdvanceRequest.employee_id == emp.id)).all())
        assert moved == 0
        assert months == [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)]
