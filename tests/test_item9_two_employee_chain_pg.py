"""Item 9 (a), second scenario: two employees, allowances, a salary change notice and a retroactive advance payment,
Nov 2026 -> Jan 2027 on real PostgreSQL through the real routes. Synthetic data, hand oracle.
E1 basic 6000, E2 basic 3000 (both hired 2026-01-01).
Nov: E2 gets housing 200 + transport 100 (draft run) => E1 6000, E2 3300. E1 has an approved, unpaid advance of 500.
Dec: E2 basic raised to 3500 effective 2026-12-01 (applied notice). The advance is marked paid on 7 Dec with the real
payment date 20 Nov: Nov is closed, so it is retroactive and lands in December => E1 5500, E2 3500 (allowances are per
month: none in Dec). Jan 2027: nothing => 6000, 3500. Characterization of the source; no policy claim."""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run, _seed_month, _step
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


class Clock:
    today = date(2026, 11, 17)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    Clock.today = date(2026, 11, 17)
    for target in ("app.advance_workflow.today_cairo", "app.open_month.today_cairo", "app.salary_notices.today_cairo"):
        monkeypatch.setattr(target, lambda: Clock.today)


@pytest.fixture(autouse=True)
def route_sessions(pgapp, monkeypatch):
    monkeypatch.setattr("app.allowance_routes.SessionLocal", pgapp.factory)


def _second_employee(c):
    from app.models import Employee, EmployeeServicePeriod
    with c.factory.begin() as db:
        e1 = db.scalar(select(Employee).order_by(Employee.id))
        e1.hire_date = date(2026, 1, 1)
        e2 = Employee(code="MY-PG-0002", full_name="PG Employee Two", department_id=e1.department_id, position="p",
                      hire_date=date(2026, 1, 1), status="active", basic_salary=D("3000.00"), daily_hours=D("8"))
        db.add(e2); db.flush()
        db.add(EmployeeServicePeriod(employee_id=e2.id, start_date=date(2026, 1, 1), end_date=None, start_reason="synthetic"))
        return e1.id, e2.id


def _net(c, run_id):
    from app.models import PayrollItem
    with c.factory() as db:
        return {i.employee_id: i.net_pay for i in db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))}


def test_two_employees_allowances_notice_and_retroactive_advance(pgapp):
    from app.advance_workflow import approve_advance, create_advance, mark_advance_paid
    from app.models import AdvanceInstallment, AdvanceRequest, PayrollItem, PayrollItemAllowance, SalaryChangeNotice
    from app.models import Employee
    from app.salary_notices import apply_salary_change
    c = pgapp; _login(c)
    e1, e2 = _second_employee(c)
    for ms, me in ((date(2026, 11, 1), date(2026, 11, 30)), (date(2026, 12, 1), date(2026, 12, 31)),
                   (date(2027, 1, 1), date(2027, 1, 31))):
        _seed_month(c, ms, me)

    with c.factory.begin() as db:
        adv_id = create_advance(db, employee_id=e1, request_date=date(2026, 11, 17), amount=D("500"), reason="Synthetic",
                                advance_type="regular", actor="pg-admin").id
        approve_advance(db, db.get(AdvanceRequest, adv_id), "pg-admin")

    nov_id, tok = _run(c, 2026, 11)
    with c.factory() as db:
        item2 = db.scalar(select(PayrollItem.id).where(PayrollItem.payroll_run_id == nov_id, PayrollItem.employee_id == e2))
    form = {k: "0" for k in ("housing", "transport", "meal", "communication", "job_nature", "supervisory",
                             "cost_of_living", "shift", "uniform", "other")}
    form.update(housing="200", transport="100", other_note="", csrf_token=_csrf(c.get(f"/payroll/items/{item2}/allowances")))
    r = c.post(f"/payroll/items/{item2}/allowances", data=form, follow_redirects=False)
    assert "error" not in r.headers["location"], r.headers["location"]
    _step(c, nov_id, tok, "approve", "close")
    assert _net(c, nov_id) == {e1: D("6000.00"), e2: D("3300.00")}

    Clock.today = date(2026, 12, 7)
    with c.factory.begin() as db:
        emp2 = db.get(Employee, e2)
        apply_salary_change(db, emp2, D("3500.00"), date(2026, 12, 1), "Synthetic raise", actor_role="finance",
                            actor_label="synthetic", audit_actor="pg-admin")
    with pytest.raises(ValueError, match="reason is required"):
        with c.factory.begin() as db:
            mark_advance_paid(db, db.get(AdvanceRequest, adv_id), "pg-admin", paid_on=date(2026, 11, 20), today=Clock.today)
    with c.factory.begin() as db:
        first = mark_advance_paid(db, db.get(AdvanceRequest, adv_id), "pg-admin", paid_on=date(2026, 11, 20),
                                  reason="Synthetic late entry", today=Clock.today)
    assert first == date(2026, 12, 1)
    dec_id, tok = _run(c, 2026, 12); _step(c, dec_id, tok, "approve", "close")
    Clock.today = date(2027, 1, 7)
    jan_id, tok = _run(c, 2027, 1); _step(c, jan_id, tok, "approve", "close")

    assert _net(c, dec_id) == {e1: D("5500.00"), e2: D("3500.00")}
    assert _net(c, jan_id) == {e1: D("6000.00"), e2: D("3500.00")}
    with c.factory() as db:
        adv = db.get(AdvanceRequest, adv_id)
        assert (adv.status, adv.retroactive_for_month, adv.payroll_month) == ("deducted", date(2026, 11, 1), date(2026, 12, 1))
        assert [i.applied_payroll_run_id for i in db.scalars(select(AdvanceInstallment))][-1] == dec_id
        assert sorted(a.kind for a in db.scalars(select(PayrollItemAllowance))) == ["housing", "transport"]
        assert db.scalar(select(SalaryChangeNotice.new_salary).where(SalaryChangeNotice.employee_id == e2)) == D("3500.00")
