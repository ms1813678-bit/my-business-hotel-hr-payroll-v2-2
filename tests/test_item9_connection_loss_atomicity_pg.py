"""Item 9 (b), Linux part: a connection killed in the middle of a write leaves no half-done advance payment or
payroll close. pg_terminate_backend is the closest in-process stand-in for a power cut (the server rolls the open
transaction back on restart); the true immediate-shutdown test is in docs/ITEM9_OUTAGE_TEST_PLAN.md. Synthetic data."""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, OperationalError

from tests.test_g4_payroll_real_pg_chain import _run, _step
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def _kill(c, session):
    pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
    with c.factory.kw["bind"].connect() as killer:
        killer.execution_options(isolation_level="AUTOCOMMIT").execute(
            text("SELECT pg_terminate_backend(:p)"), {"p": pid})


def test_killed_connection_during_advance_payment_leaves_it_approved_and_unpaid(pgapp, monkeypatch):
    from app.advance_workflow import approve_advance, create_advance, mark_advance_paid
    from app.models import AdvanceInstallment, AdvanceRequest, Employee
    c = pgapp
    monkeypatch.setattr("app.advance_workflow.today_cairo", lambda: date(2026, 11, 17))
    with c.factory.begin() as db:
        emp = db.scalar(select(Employee.id))
        adv_id = create_advance(db, employee_id=emp, request_date=date(2026, 11, 17), amount=D("500"),
                                reason="Synthetic", advance_type="regular", actor="pg-admin").id
    with c.factory.begin() as db:
        approve_advance(db, db.get(AdvanceRequest, adv_id), "pg-admin")
    db = c.factory()
    mark_advance_paid(db, db.get(AdvanceRequest, adv_id), "pg-admin", paid_on=date(2026, 11, 17), today=date(2026, 11, 17))
    db.flush()                                                   # written, not committed
    _kill(c, db)                                                 # the power goes
    with pytest.raises((OperationalError, DBAPIError)):
        db.commit()
    db.close()
    with c.factory() as db2:
        adv = db2.get(AdvanceRequest, adv_id)
        assert adv.status == "approved" and adv.paid_at is None and adv.paid_by is None
        rows = list(db2.scalars(select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == adv_id)))
        assert rows and all(r.status == "scheduled" and r.applied_payroll_run_id is None for r in rows)
    with c.factory.begin() as db3:                                # after the outage the same action works once
        mark_advance_paid(db3, db3.get(AdvanceRequest, adv_id), "pg-admin", paid_on=date(2026, 11, 17), today=date(2026, 11, 17))
    with c.factory() as db4:
        assert db4.get(AdvanceRequest, adv_id).status == "paid"


def test_killed_connection_during_payroll_close_leaves_the_run_approved_with_no_advance_consumed(pgapp):
    from app.models import AdvanceInstallment, PayrollRun
    from app.payroll_workflow import close_payroll_run
    c = pgapp; _login(c)
    run_id, tok = _run(c, 2026, 10); _step(c, run_id, tok, "approve")
    db = c.factory()
    close_payroll_run(db, db.get(PayrollRun, run_id), "pg-admin")
    db.flush()
    _kill(c, db)
    with pytest.raises((OperationalError, DBAPIError)):
        db.commit()
    db.close()
    with c.factory() as db2:
        assert db2.get(PayrollRun, run_id).status == "approved"
        assert all(i.applied_payroll_run_id is None for i in db2.scalars(select(AdvanceInstallment)))
    _step(c, run_id, tok, "close")
    with c.factory() as db3:
        assert db3.get(PayrollRun, run_id).status == "closed"
