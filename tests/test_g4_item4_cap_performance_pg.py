"""Item 4ب on real PostgreSQL (synthetic data only): the regular-advance cap is 25% of (basic + that month's
performance bonus), exercised through the real prepared payroll month, not a stand-in database.
Hand figures, basic 6000, seed already holds a paid regular advance of 1000 in October.
Performance bonus 600 on the October item: cap = (6000+600)*25% = 1650.00, room left = 650.00."""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def test_cap_counts_performance_bonus_of_the_prepared_month_on_pg(pgapp, monkeypatch):
    import app.advance_workflow as aw
    from app.models import Employee, PayrollItem
    c = pgapp; _login(c)
    monkeypatch.setattr(aw, "today_cairo", lambda: date(2026, 10, 20))
    run_id, tok = _run(c, 2026, 10)
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id)).id
        # before any bonus: cap 1500.00, room 500.00
        with pytest.raises(ValueError, match="limit is 1500.00"):
            aw.create_advance(db, employee_id=emp, request_date=date(2026, 10, 20), amount=D("500.01"),
                              reason="r", advance_type="regular", actor="pg-admin")
        db.rollback()
    r = c.post(f"/payroll/items/{item}/update", data={"csrf_token": tok, "performance_bonus": "600"},
               follow_redirects=False)
    assert "error" not in r.headers["location"]
    with c.factory() as db:
        with pytest.raises(ValueError, match="limit is 1650.00"):
            aw.create_advance(db, employee_id=emp, request_date=date(2026, 10, 20), amount=D("650.01"),
                              reason="r", advance_type="regular", actor="pg-admin")
        db.rollback()
        req = aw.create_advance(db, employee_id=emp, request_date=date(2026, 10, 20), amount=D("650.00"),
                                reason="r", advance_type="regular", actor="pg-admin")
        assert req.amount == D("650.00")
        db.commit()
        aw.approve_advance(db, req, "pg-admin"); db.flush()
        # the October run is already prepared, so the paid advance deducts in the next run (existing rule)
        first = aw.mark_advance_paid(db, req, "pg-admin", paid_on=date(2026, 10, 20), today=date(2026, 10, 20))
        assert first == date(2026, 11, 1) and req.status == "paid" and req.amount == D("650.00")


def test_later_month_bonus_never_counts_for_an_earlier_month_cap_on_pg(pgapp, monkeypatch):
    """A November run holding a 600.00 bonus for the same employee exists BEFORE the October run is prepared.
    October's own bonus is 0, so the October cap stays (6000+0)*25% = 1500.00; room = 1500 - 1000 seeded = 500.00."""
    import app.advance_workflow as aw
    from app.models import Employee, PayrollItem, PayrollRun
    c = pgapp; _login(c)
    monkeypatch.setattr(aw, "today_cairo", lambda: date(2026, 10, 20))
    with c.factory() as db:
        emp = db.scalar(select(Employee))
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                         status="draft", created_by="t")
        db.add(run); db.flush()
        db.add(PayrollItem(payroll_run_id=run.id, employee_id=emp.id, employee_code_snapshot=emp.code,
                           employee_name_snapshot="A", department_name_snapshot="d", position_snapshot="p",
                           salary_basis=D("6000"), base_salary=D("6000"), daily_hours=D("8"),
                           performance_bonus=D("600.00"), net_pay=D("0"), overtime_amount=D("0")))
        eid = emp.id; db.commit()
    _run(c, 2026, 10)
    with c.factory() as db:
        with pytest.raises(ValueError, match="limit is 1500.00"):
            aw.create_advance(db, employee_id=eid, request_date=date(2026, 10, 20), amount=D("500.01"),
                              reason="r", advance_type="regular", actor="pg-admin")
        db.rollback()
        req = aw.create_advance(db, employee_id=eid, request_date=date(2026, 10, 20), amount=D("500.00"),
                                reason="r", advance_type="regular", actor="pg-admin")
        assert req.amount == D("500.00")
        db.commit()
