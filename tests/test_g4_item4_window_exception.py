"""Item 4, letter j: the advance request-window exception (synthetic data, SQLite stand-in like test_advance_routes).
Mo, 28 Nov 2026 20:11:44 (read in meaning, relayed by Main): advance requests stay allowed only on days 15-22 of the month, and an
exception to that window exists. The mandatory written reason mirrors the cap-exception decision (29 Nov 2026 00:44:47). The roles that
may grant it are an OPEN QUESTION to Mo (sent 30 Nov 2026 16:58); the tests read the parameterised WINDOW_EXCEPTION_ROLES, so his
answer is a one-line change. Fixed "today" is 2026-11-17 (inside the window); day 10 is outside it, same month, not in the future."""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

import app.advance_workflow as aw
from app.models import AdvanceRequest, AuditLog, Employee
from tests.test_advance_routes import advance_client, csrf, login  # noqa: F401

INSIDE = date(2026, 11, 17)
OUTSIDE = date(2026, 11, 10)


def _create(db, emp, request_date=OUTSIDE, amount="1000", **kw):
    kw.setdefault("advance_type", "regular")
    return aw.create_advance(db, employee_id=emp, request_date=request_date, amount=D(amount), reason="r", actor="u", **kw)


def _emp(c):
    with c.test_session_factory() as db:
        return db.scalars(select(Employee)).first().id


@pytest.mark.parametrize("role", list(aw.WINDOW_EXCEPTION_ROLES))
def test_each_allowed_role_can_grant_an_exception_with_a_reason(advance_client, role):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, window_exception=True, window_exception_reason="  Urgent repair  ", actor_role=role)
        db.commit()
        assert (r.window_exception, r.window_exception_reason, r.window_exception_by) == (True, "Urgent repair", "u")
        assert r.window_exception_at is not None and r.status == "pending" and r.request_date == OUTSIDE
        audit = db.scalars(select(AuditLog).where(AuditLog.action == "advance_window_exception")).all()
        assert len(audit) == 1 and audit[0].reason == "Urgent repair" and audit[0].new_value == "2026-11-10"


@pytest.mark.parametrize("kw", [
    dict(window_exception=True, window_exception_reason="", actor_role="system_admin"),            # no reason
    dict(window_exception=True, window_exception_reason="ab", actor_role="finance"),               # too short
    dict(window_exception=True, window_exception_reason="   ", actor_role="finance"),              # blank
    dict(window_exception=True, window_exception_reason="Urgent", actor_role="assistant_manager"),
    dict(window_exception=True, window_exception_reason="Urgent", actor_role=None),
    dict(window_exception=False, window_exception_reason="Urgent", actor_role="system_admin"),     # reason without the tick
], ids=["no-reason", "short", "blank", "assistant", "no-role", "reason-without-flag"])
def test_exception_refused_and_nothing_stored(advance_client, kw):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        with pytest.raises(aw.WindowExceptionError):
            _create(db, emp, **kw)
        db.rollback()
        assert db.scalar(select(AdvanceRequest)) is None


def test_without_the_exception_the_window_still_refuses(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        with pytest.raises(ValueError, match="day 15 through day 22"):
            _create(db, emp)
        r = _create(db, emp, request_date=INSIDE)
        assert r.window_exception is False and r.window_exception_reason is None


def test_exception_flag_on_a_request_inside_the_window_is_not_stored(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, request_date=INSIDE, window_exception=True,
                    window_exception_reason="Just in case", actor_role="finance")
        assert (r.window_exception, r.window_exception_reason, r.window_exception_by, r.window_exception_at) == (False, None, None, None)
        db.flush()  # the reason is not lost: one audit row says the flag was not needed
        row = db.scalar(select(AuditLog).where(AuditLog.action == "advance_window_exception_not_needed"))
        assert row is not None and row.reason == "Just in case" and row.new_value == "2026-11-17"
        assert db.scalar(select(AuditLog).where(AuditLog.action == "advance_window_exception")) is None


def test_an_installment_advance_can_use_the_window_exception(advance_client):
    """The window rule blocks installment advances too, so the exception covers both types."""
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, advance_type="installment", amount="9000", window_exception=True,
                    window_exception_reason="Urgent", actor_role="system_admin")
        assert r.window_exception is True and r.advance_type == "installment"


def test_the_exception_never_bypasses_the_other_date_rules(advance_client):
    """Only the day-of-month window is relaxed: another month and a future date still refuse."""
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        with pytest.raises(ValueError, match="current month"):
            _create(db, emp, request_date=date(2026, 10, 10), window_exception=True,
                    window_exception_reason="Urgent", actor_role="system_admin")
        db.rollback()
        with pytest.raises(ValueError, match="future"):
            _create(db, emp, request_date=date(2026, 11, 25), window_exception=True,
                    window_exception_reason="Urgent", actor_role="system_admin")
        db.rollback()
        assert db.scalar(select(AdvanceRequest)) is None


def test_route_roundtrip_outside_the_window(advance_client):
    c = advance_client
    login(c)
    token = csrf(c.get("/advances"))
    data = {"csrf_token": token, "employee_id": str(c.test_employee_id), "request_date": "2026-11-10",
            "amount": "1000.00", "advance_type": "regular", "reason": "Synthetic",
            "submission_key": "k" * 32, "window_exception": "1", "window_exception_reason": "Urgent repair"}
    r = c.post("/advances", data=data, follow_redirects=False)
    assert r.headers["location"] == "/advances", r.headers["location"]
    with c.test_session_factory() as db:
        row = db.scalar(select(AdvanceRequest))
        assert (row.window_exception, row.window_exception_reason, row.window_exception_by) == (
            True, "Urgent repair", "advance-admin")


def test_route_refusal_without_a_reason_shows_the_window_error(advance_client):
    c = advance_client
    login(c)
    token = csrf(c.get("/advances"))
    data = {"csrf_token": token, "employee_id": str(c.test_employee_id), "request_date": "2026-11-10",
            "amount": "1000.00", "advance_type": "regular", "reason": "Synthetic",
            "submission_key": "k" * 32, "window_exception": "1", "window_exception_reason": ""}
    r = c.post("/advances", data=data, follow_redirects=False)
    assert r.headers["location"] == "/advances?error=window_exception", r.headers["location"]
    with c.test_session_factory() as db:
        assert db.scalar(select(AdvanceRequest)) is None
    page = c.get("/advances?error=window_exception")
    assert "الاستثناء من فترة الطلب غير مقبول" in page.text


def test_screen_shows_the_window_tick_box_to_allowed_roles_never_pre_ticked(advance_client):
    import re
    c = advance_client; login(c)
    html = c.get("/advances").text
    assert 'name="window_exception"' in html and 'name="window_exception_reason"' in html
    assert "استثناء من فترة الطلب (15 إلى 22)" in html
    assert "checked" not in re.search(r'<input[^>]*name="window_exception"[^>]*>', html).group(0)
    assert 'windowException.checked' in html  # the browser date rule steps aside only when the box is ticked


def test_screen_hides_the_window_tick_box_from_other_roles(advance_client):
    from tests.test_g4_item4_cap_exception import _login_as
    c = advance_client; _login_as(c, "asst-screen", "assistant_manager")
    assert 'name="window_exception"' not in c.get("/advances").text
