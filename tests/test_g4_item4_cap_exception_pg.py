"""Item 4 letter z: the cap exception on real PostgreSQL 16 (migration 0091): the database check refuses an exception without a written
reason, without who/when/over amount, on an installment advance, and an unflagged row needs none of them. Also the full route on PG."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _row(emp, **kw):
    from app.models import AdvanceRequest
    base = dict(employee_id=emp, request_date=date(2026, 11, 17), payroll_month=date(2026, 11, 1), amount=D("2000"),
                salary_basis=D("6000"), reason="r", status="pending", created_by="t")
    base.update(kw)
    return AdvanceRequest(**base)


OK = dict(cap_exception=True, cap_exception_reason="Medical emergency", cap_exception_by="t",
          cap_exception_at=datetime.utcnow(), cap_exception_over=D("500"))


@pytest.mark.parametrize("bad", [
    dict(cap_exception_reason=None), dict(cap_exception_reason="  "), dict(cap_exception_reason="ab"),
    dict(cap_exception_by=None), dict(cap_exception_at=None), dict(cap_exception_over=None),
    dict(cap_exception_over=D("0")), dict(advance_type="installment")],
    ids=["no-reason", "blank", "short", "no-by", "no-at", "no-over", "zero-over", "installment"])
def test_pg_check_refuses_an_incomplete_exception(pgapp, bad):
    from app.models import Employee
    c = pgapp
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        db.add(_row(emp, **{**OK, **bad}))
        with pytest.raises(IntegrityError, match="ck_advance_requests_cap_exception"):
            db.flush()


def test_pg_complete_exception_and_plain_rows_are_accepted(pgapp):
    from app.models import AdvanceRequest, Employee
    c = pgapp
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        db.add_all([_row(emp, **OK), _row(emp)]); db.commit()
        assert [r.cap_exception for r in db.scalars(select(AdvanceRequest).where(AdvanceRequest.created_by == 't').order_by(AdvanceRequest.id))] == [True, False]


def test_pg_route_exception_roundtrip(pgapp, monkeypatch):
    from app.models import AdvanceRequest
    import app.advance_workflow as aw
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
    data = {"csrf_token": tok, "employee_id": str(emp), "request_date": "2026-11-17", "amount": "2000.00",
            "advance_type": "regular", "reason": "Synthetic", "submission_key": "k" * 32,
            "cap_exception": "1", "cap_exception_reason": "Medical emergency"}
    r = c.post("/advances", data=data, follow_redirects=False)
    assert r.headers["location"] == "/advances", r.headers["location"]
    with c.factory() as db:
        row = db.scalar(select(AdvanceRequest).where(AdvanceRequest.amount == D("2000.00")))
        assert (row.cap_exception, row.cap_exception_over, row.cap_exception_by) == (True, D("500.00"), "pg-admin")  # 6000 basis: cap 1500


def test_pg_recheck_in_the_deduction_month_enforces_limit_and_keeps_the_check_valid(pgapp):
    """Reviewer 3 gap on PostgreSQL: basis 6000 -> cap 1500, limit 6000 (100% of basis). Others reserved in the deduction month count."""
    from app.models import AdvanceRequest, Employee
    import app.advance_workflow as aw
    c = pgapp
    dec = date(2026, 12, 1)
    with c.factory() as db:
        emp = db.scalar(select(Employee)).id
        r = _row(emp, **{**OK, "amount": D("2000"), "cap_exception_over": D("500"), "status": "approved"})
        other = _row(emp, payroll_month=dec, amount=D("4100"), status="approved", created_by="t2")
        db.add_all([r, other]); db.flush()
        with pytest.raises(ValueError, match="too much"):
            aw._recheck_cap_exception(db, r, dec, "u", "too much")  # 4100 + 2000 = 6100 > 6000
        other.amount = D("700"); db.flush()  # 700 + 2000 - 1500 = 1200 over
        aw._recheck_cap_exception(db, r, dec, "u", "too much"); db.flush()
        assert (r.cap_exception, r.cap_exception_over) == (True, D("1200.00"))
        other.amount = D("100"); db.flush()  # 100 + 2000 - 1500 = 600 over, still a valid row
        aw._recheck_cap_exception(db, r, dec, "u", "too much"); db.flush()
        assert r.cap_exception_over == D("600.00")
