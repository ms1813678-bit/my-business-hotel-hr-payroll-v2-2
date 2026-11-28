"""CURRENT BEHAVIOUR PENDING OWNER DECISION (item 4ب). Do not change this test to fit a code change unless the
owner decided; it exists so the behaviour is not altered by accident.
Real PostgreSQL, synthetic data. Basic 6000, October run already prepared, performance bonus 600 on the October
item, so the October cap is (6000+600)*25% = 1650.00 and a regular advance of 1650.00 is created and approved.
Because the October run is already prepared, mark-paid moves the first deduction to November, where no payroll
item exists, so the November cap is basic only (1500.00) and payment is refused with ValueError."""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def test_current_behaviour_pending_owner_decision_mark_paid_refused_in_moved_month_without_bonus(pgapp, monkeypatch):
    import app.advance_workflow as aw
    from app.models import Employee, EmployeeServicePeriod, PayrollItem
    c = pgapp; _login(c)
    monkeypatch.setattr(aw, "today_cairo", lambda: date(2026, 10, 20))
    with c.factory() as db:
        e1 = db.scalar(select(Employee))
        e = Employee(code="MY-PG-0002", full_name="Synthetic E2", department_id=e1.department_id, position="p",
                     hire_date=date(2026, 10, 1), status="active", basic_salary=D("6000.00"), daily_hours=D("8"))
        db.add(e); db.flush()
        db.add(EmployeeServicePeriod(employee_id=e.id, start_date=date(2026, 10, 1), end_date=None,
                                     start_reason="synthetic"))
        eid = e.id; db.commit()
    run_id, tok = _run(c, 2026, 10)
    with c.factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id,
                                                   PayrollItem.employee_id == eid)).id
    r = c.post(f"/payroll/items/{item}/update", data={"csrf_token": tok, "performance_bonus": "600"},
               follow_redirects=False)
    assert "error" not in r.headers["location"]
    with c.factory() as db:
        req = aw.create_advance(db, employee_id=eid, request_date=date(2026, 10, 20), amount=D("1650.00"),
                                reason="r", advance_type="regular", actor="pg-admin")
        aw.approve_advance(db, req, "pg-admin"); db.flush()
        assert req.status == "approved"
        with pytest.raises(ValueError, match="limit would be exceeded in the deduction month"):
            aw.mark_advance_paid(db, req, "pg-admin", paid_on=date(2026, 10, 20), today=date(2026, 10, 20))
