"""Item 4, letter j: the window exception on real PostgreSQL 16 (migration 0101): the database check refuses an exception without a
written reason or without who/when, and an unflagged row needs none of them. Also the full route on PG (day 10 is outside the
window; fixed "today" 2026-11-17 is inside it)."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _row(emp, **kw):
    from app.models import AdvanceRequest
    base = dict(employee_id=emp, request_date=date(2026, 11, 10), payroll_month=date(2026, 11, 1), amount=D("1000"),
                salary_basis=D("6000"), reason="r", status="pending", created_by="t")
    base.update(kw)
    return AdvanceRequest(**base)


OK = dict(window_exception=True, window_exception_reason="Urgent repair", window_exception_by="t",
          window_exception_at=datetime.utcnow())


@pytest.mark.parametrize("bad", [
    dict(window_exception_reason=None), dict(window_exception_reason="  "), dict(window_exception_reason="ab"),
    dict(window_exception_by=None), dict(window_exception_at=None)],
    ids=["no-reason", "blank", "short", "no-by", "no-at"])
def test_pg_check_refuses_an_incomplete_exception(pgapp, bad):
    from app.models import Employee
    c = pgapp
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        db.add(_row(emp, **{**OK, **bad}))
        with pytest.raises(IntegrityError, match="ck_advance_requests_window_exception"):
            db.flush()


def test_pg_complete_exception_and_plain_rows_are_accepted(pgapp):
    from app.models import AdvanceRequest, Employee
    c = pgapp
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        db.add_all([_row(emp, **OK), _row(emp, request_date=date(2026, 11, 17))]); db.commit()
        assert [r.window_exception for r in db.scalars(select(AdvanceRequest).where(AdvanceRequest.created_by == 't').order_by(AdvanceRequest.id))] == [True, False]


def test_pg_route_exception_roundtrip(pgapp, monkeypatch):
    from app.models import AdvanceRequest
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 17)
    monkeypatch.setattr("app.advance_workflow.today_cairo", FixedDate.today)
    monkeypatch.setattr("app.advance_workflow.date", FixedDate)
    c = pgapp; _login(c)
    tok = _csrf(c.get("/advances"))
    from app.models import Employee
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
    data = {"csrf_token": tok, "employee_id": str(emp), "request_date": "2026-11-10", "amount": "1000.00",
            "advance_type": "regular", "reason": "Synthetic", "submission_key": "k" * 32,
            "window_exception": "1", "window_exception_reason": "Urgent repair"}
    r = c.post("/advances", data=data, follow_redirects=False)
    assert r.headers["location"] == "/advances", r.headers["location"]
    with c.factory() as db:
        row = db.scalar(select(AdvanceRequest).where(AdvanceRequest.amount == D("1000.00"), AdvanceRequest.created_by != "t").order_by(AdvanceRequest.id.desc()))
        assert (row.window_exception, row.window_exception_reason, row.window_exception_by) == (
            True, "Urgent repair", "pg-admin")
