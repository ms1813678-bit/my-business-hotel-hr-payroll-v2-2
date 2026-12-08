"""A weight raised after the draft was created reaches the salary (reviewer3 M5 on 438ce82).

The absence days were written once, when the run was created, so raising a day's weight to 2 on a draft month left the
deduction at one day while the department workbook read the live weights and showed two. The recompute now re-reads
the days from the register's current weights for a month that is not locked, and leaves a figure HR typed alone.
Real PG, py3.11, synthetic data.
"""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_chain import _run, _seed_month
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def _absence_day(c, day):
    from app.models import Employee, LeaveRegisterEntry

    with c.factory.begin() as db:
        employee_id = db.scalar(select(Employee.id).limit(1))
        db.add(LeaveRegisterEntry(employee_id=employee_id, work_date=date(2026, 11, day), code="U",
                                  source="test", recorded_by="t"))
    return employee_id


def _item(db, run_id):
    from app.models import PayrollItem

    return db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))


def test_a_weight_raised_after_the_draft_reaches_the_salary(pgapp):
    from app.absence_weight_service import set_weight
    from app.models import AdminAccount, PayrollRun
    from app.payroll_workflow import refresh_payroll_figures

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    employee_id = _absence_day(c, 3)
    run_id, _tok = _run(c, 2026, 11)

    with c.factory() as db:
        item = _item(db, run_id)
        assert D(item.absence_days) == D("1")
        one_day_deduction = D(item.absence_deduction)
        assert one_day_deduction == D("200.00")          # 6000 / 30 days x 1

    # HR raises the weight on the draft month after the run exists.
    with c.factory.begin() as db:
        actor = db.scalar(select(AdminAccount).limit(1))
        set_weight(db, actor=actor, employee_id=employee_id, work_date=date(2026, 11, 3), weight=2,
                   reason="synthetic")

    with c.factory.begin() as db:
        run = db.get(PayrollRun, run_id)
        changed = refresh_payroll_figures(db, run)
        item = _item(db, run_id)
        assert D(item.absence_days) == D("2")
        assert D(item.absence_deduction) == D("400.00")
        assert changed == [item.employee_code_snapshot]

    # Approval now refuses, because the figures the reviewer saw are not the stored ones any more.
    page = c.get(f"/payroll/runs/{run_id}").text
    assert "400" in page


def test_a_figure_hr_typed_is_not_replaced_by_the_weights(pgapp):
    from app.models import PayrollRun
    from app.payroll_workflow import refresh_payroll_figures

    c = pgapp
    _login(c)
    _seed_month(c, date(2026, 11, 1), date(2026, 11, 30))
    _absence_day(c, 3)
    run_id, tok = _run(c, 2026, 11)
    with c.factory() as db:
        item_id = _item(db, run_id).id

    response = c.post(f"/payroll/items/{item_id}/update",
                      data={"csrf_token": tok, "absence_days": "3"}, follow_redirects=False)
    assert response.status_code == 303

    with c.factory.begin() as db:
        item = db.get(type(_item(db, run_id)), item_id)
        assert item.absence_days_manual is True
        assert D(item.absence_days) == D("3")
        changed = refresh_payroll_figures(db, db.get(PayrollRun, run_id))
        assert D(item.absence_days) == D("3")            # HR's own figure survives the refresh
        assert D(item.absence_deduction) == D("600.00")
        assert changed == []
