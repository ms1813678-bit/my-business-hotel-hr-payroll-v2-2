"""Item 9 (a): Oct 2026 -> Feb 2027 on real PostgreSQL, through the real routes and workflow, synthetic data only.
Hand oracle (basic 6000, one synthetic employee):
Oct 5100 (fixture: 1000 advance, +300, -200). Nov: advance A 1400 at 25/50 => 4600.
Policy then 30/60. Dec: B 1700 (needs 30%: cap 1800) and C 100 requested at 30/60, policy reset to 25/50 BEFORE C is
approved; C keeps 30 and still fits (1700+100 = 1800) => 4200. Jan 2027 (year rollover) at 25/50: D 1500 ok, a 1600
request is refused => 4500. Feb: nothing => 6000. Characterization of the source; no policy claim."""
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
    monkeypatch.setattr("app.advance_workflow.today_cairo", lambda: Clock.today)


@pytest.fixture(autouse=True)
def policy_sessions(pgapp, monkeypatch):
    monkeypatch.setattr("app.advance_policy_routes.SessionLocal", pgapp.factory)


def _policy(c, ordinary, exceptional, reason):
    from app.advance_policy import current_policy
    with c.factory() as db:
        expected = current_policy(db)[2]
    tok = _csrf(c.get("/settings/advance-policy"))
    r = c.post("/settings/advance-policy", data=dict(csrf_token=tok, ordinary=ordinary, exceptional=exceptional,
               reason=reason, expected_id=str(expected or "")), follow_redirects=False)
    assert "saved=1" in r.headers["location"], r.headers["location"]


def _advance(c, amount, on, pay=True, approve=True):
    from app.advance_workflow import approve_advance, create_advance, mark_advance_paid
    from app.models import Employee
    Clock.today = on
    with c.factory.begin() as db:
        emp = db.scalar(select(Employee.id))
        adv = create_advance(db, employee_id=emp, request_date=on, amount=D(amount), reason="Synthetic",
                             advance_type="regular", actor="pg-admin")
        adv_id = adv.id
    if approve:
        _approve_pay(c, adv_id, on, pay)
    return adv_id


def _approve_pay(c, adv_id, on, pay=True):
    from app.advance_workflow import approve_advance, mark_advance_paid
    from app.models import AdvanceRequest
    Clock.today = on
    with c.factory.begin() as db:
        adv = db.get(AdvanceRequest, adv_id)
        approve_advance(db, adv, "pg-admin"); db.flush(); db.refresh(adv)
        if pay:
            mark_advance_paid(db, adv, "pg-admin", paid_on=on, today=on)


def _nets(c):
    from app.models import PayrollItem, PayrollRun
    with c.factory() as db:
        return {r.period_start: db.scalar(select(PayrollItem.net_pay).where(PayrollItem.payroll_run_id == r.id))
                for r in db.scalars(select(PayrollRun))}


def test_five_month_chain_across_the_year_boundary_with_policy_changes(pgapp):
    from app.advance_workflow import create_advance
    from app.models import AdvanceInstallment, AdvanceRequest, Employee, PayrollRun
    c = pgapp; _login(c)
    for ms, me in ((date(2026, 11, 1), date(2026, 11, 30)), (date(2026, 12, 1), date(2026, 12, 31)),
                   (date(2027, 1, 1), date(2027, 1, 31)), (date(2027, 2, 1), date(2027, 2, 28))):
        _seed_month(c, ms, me)
    oct_id, tok = _run(c, 2026, 10); _step(c, oct_id, tok, "approve", "close")

    a = _advance(c, "1400", date(2026, 11, 17))
    nov_id, tok = _run(c, 2026, 11); _step(c, nov_id, tok, "approve", "close")

    _policy(c, "30", "60", "Synthetic raise")
    b = _advance(c, "1700", date(2026, 12, 16))
    c_id = _advance(c, "100", date(2026, 12, 17), approve=False)
    _policy(c, "25", "50", "Synthetic reset")
    _approve_pay(c, c_id, date(2026, 12, 20))
    dec_id, tok = _run(c, 2026, 12); _step(c, dec_id, tok, "approve", "close")

    d = _advance(c, "1500", date(2027, 1, 17))
    Clock.today = date(2027, 1, 18)
    with pytest.raises(ValueError):
        with c.factory.begin() as db:
            create_advance(db, employee_id=db.scalar(select(Employee.id)), request_date=date(2027, 1, 18),
                           amount=D("1600"), reason="Synthetic", advance_type="regular", actor="pg-admin")
    jan_id, tok = _run(c, 2027, 1); _step(c, jan_id, tok, "approve", "close")
    feb_id, tok = _run(c, 2027, 2); _step(c, feb_id, tok, "approve", "close")

    assert _nets(c) == {date(2026, 10, 1): D("5100.00"), date(2026, 11, 1): D("4600.00"),
                        date(2026, 12, 1): D("4200.00"), date(2027, 1, 1): D("4500.00"),
                        date(2027, 2, 1): D("6000.00")}
    with c.factory() as db:
        snaps = {r.id: (r.ordinary_percent_snapshot, r.exceptional_percent_snapshot)
                 for r in db.scalars(select(AdvanceRequest))}
        # 0123_advance_exception_100 (Mo, 5 Dec 2026): the exception ceiling default is 100% of the cap basis,
        # so a request made before any saved policy records 25/100 instead of the old 25/50.
        assert snaps[a] == (D(25), D(100)) and snaps[b] == (D(30), D(60))
        assert snaps[c_id] == (D(30), D(60)) and snaps[d] == (D(25), D(50))
        assert {r.status for r in db.scalars(select(AdvanceRequest))} == {"deducted"}
        applied = [i.applied_payroll_run_id for i in db.scalars(select(AdvanceInstallment))]
        assert len(applied) == 5 and None not in applied and len(set(applied)) == 4  # Dec has two (B and C)
        assert [r.status for r in db.scalars(select(PayrollRun).order_by(PayrollRun.period_start))] == ["closed"] * 5
