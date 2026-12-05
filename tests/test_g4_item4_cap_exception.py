"""Item 4 letter z, step 1: the advance cap exception (synthetic data, SQLite stand-in like test_advance_routes).
Mo, 29 Nov 2026 12:42:42 AM: an exception above the 25% cap exists for the HR manager and the finance manager only; 12:44:47 AM ("1", reply to
Main's 12:44:02 question): the reason is mandatory and recorded. Mo 1:22:48 AM ("توصيتك"): the exception HAS an upper limit; the number is Mo's decision (Mo, 29 Nov 2026 1:57:32 AM, text "جوبتك 50%" (exact spelling), a native reply to the assistant's 1:27:49 AM mockup message that said the 50% was provisional (Mo wrote only the 50%; "of basic, twice the 25% cap" is the assistant's reading, as the cap is on basic per Mo 12:41:54 AM)): the month's regular advances may not exceed 50%
of the cap basis (2500.00 here). WRITER DEFAULTS (questions open for Mo): the exception covers ONE advance, no second approver, only the part over the cap is kept for reports. Employee basic 5000, cap 1250.00 (the cap basis for the month has no
bonus item, so the cap is the same with or without the basic-only change)."""
from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import select

import app.advance_workflow as aw
from app.models import AdminAccount, AdvanceRequest, AuditLog, Employee
from app.security import hash_password
from tests.test_advance_routes import advance_client, csrf, login  # noqa: F401

D17 = date(2026, 11, 17)


def _create(db, emp, amount, **kw):
    kw.setdefault("advance_type", "regular")
    return aw.create_advance(db, employee_id=emp, request_date=D17, amount=D(amount), reason="r", actor="u", **kw)


def _emp(c):
    with c.test_session_factory() as db:
        return db.scalars(select(Employee)).first().id


@pytest.mark.parametrize("role", ["system_admin", "finance"])
def test_both_managers_can_grant_an_exception_with_a_reason(advance_client, role):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "2000", cap_exception=True, cap_exception_reason="  Medical emergency  ", actor_role=role)
        db.commit()
        assert (r.cap_exception, r.cap_exception_reason, r.cap_exception_by, r.cap_exception_over) == (
            True, "Medical emergency", "u", D("750.00"))  # 2000 - 1250
        assert r.cap_exception_at is not None and r.status == "pending"
        audit = db.scalars(select(AuditLog).where(AuditLog.action == "advance_cap_exception")).all()
        assert len(audit) == 1 and audit[0].reason == "Medical emergency" and "over=750.00" in audit[0].new_value


@pytest.mark.parametrize("kw", [
    dict(cap_exception=True, cap_exception_reason="", actor_role="system_admin"),          # no reason
    dict(cap_exception=True, cap_exception_reason="ab", actor_role="finance"),             # too short
    dict(cap_exception=True, cap_exception_reason="   ", actor_role="finance"),            # blank
    dict(cap_exception=True, cap_exception_reason="Medical", actor_role="assistant_manager"),
    dict(cap_exception=True, cap_exception_reason="Medical", actor_role=None),
    dict(cap_exception=True, cap_exception_reason="Medical", actor_role="system_admin", advance_type="installment"),
    dict(cap_exception=False, cap_exception_reason="Medical", actor_role="system_admin"),  # reason without the tick
], ids=["no-reason", "short", "blank", "assistant", "no-role", "installment", "reason-without-flag"])
def test_exception_refused_and_nothing_stored(advance_client, kw):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        with pytest.raises(aw.CapExceptionError):
            _create(db, emp, "2000", **kw)
        db.rollback()
        assert db.scalar(select(AdvanceRequest)) is None


def test_without_the_exception_the_cap_still_refuses(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        with pytest.raises(ValueError, match="Monthly advance limit"):
            _create(db, emp, "1250.01")
        _create(db, emp, "1250.00")


def test_exception_flag_on_a_request_that_fits_is_not_stored(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "1000", cap_exception=True, cap_exception_reason="Just in case", actor_role="finance")
        assert (r.cap_exception, r.cap_exception_over, r.cap_exception_reason) == (False, None, None)
        assert db.scalar(select(AuditLog).where(AuditLog.action == "advance_cap_exception")) is None
        db.flush()  # the reason is not lost: one audit row says the flag was not needed
        row = db.scalar(select(AuditLog).where(AuditLog.action == "advance_cap_exception_not_needed"))
        assert row is not None and row.reason == "Just in case"


def test_exception_request_passes_approve_and_paid_guards_and_covers_only_itself(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "2000", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        aw.approve_advance(db, r, "u")  # the approve guard does not refuse the exception request
        db.flush()
        aw.mark_advance_paid(db, r, "u", paid_on=D17, today=D17)
        assert r.status == "paid"
        # the exception amount counts as reserved, so there is no room left for another ordinary advance
        with pytest.raises(ValueError, match="Monthly advance limit"):
            _create(db, emp, "1")
        # a second exception needs its own reason and is recorded on its own
        r2 = _create(db, emp, "100", cap_exception=True, cap_exception_reason="Second reason", actor_role="system_admin")
        assert (r2.cap_exception, r2.cap_exception_over) == (True, D("100.00"))


def test_an_ordinary_over_cap_request_still_fails_the_approve_guard(advance_client):
    """A request that went over the cap without an exception (older row) is still refused at approval."""
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "1000")
        r.amount = D("1300")  # simulate a row that is over the cap and has no exception
        db.flush()
        with pytest.raises(ValueError, match="limit would be exceeded"):
            aw.approve_advance(db, r, "u")


def _post(c, token, role_user=None, **extra):
    data = {"csrf_token": token, "employee_id": c.test_employee_id, "request_date": "2026-11-17", "amount": "2000.00",
            "advance_type": "regular", "reason": "Synthetic request", "submission_key": uuid4().hex}
    data.update(extra)
    return c.post("/advances", data=data, follow_redirects=False)


def test_route_grants_the_exception_to_the_hr_manager_only_with_a_reason(advance_client):
    c = advance_client; login(c); token = csrf(c.get("/advances"))
    bad = _post(c, token, cap_exception="1", cap_exception_reason="")
    assert "error=cap_exception" in bad.headers["location"]
    plain = _post(c, token)
    assert "error=request" in plain.headers["location"]
    ok = _post(c, token, cap_exception="1", cap_exception_reason="Medical emergency")
    assert ok.headers["location"] == "/advances"
    with c.test_session_factory() as db:
        rows = db.scalars(select(AdvanceRequest)).all()
        assert len(rows) == 1 and rows[0].cap_exception and rows[0].cap_exception_by == "advance-admin"


def test_route_finance_may_and_assistant_manager_may_not(advance_client):
    c = advance_client
    with c.test_session_factory() as db:
        for name, role in (("fin-user", "finance"), ("asst-user", "assistant_manager")):
            db.add(AdminAccount(username=name, password_hash=hash_password("Role-Test-Password-123!"), active=True, role=role))
        db.commit()
    for name, expect_ok in (("fin-user", True), ("asst-user", False)):
        c.cookies.clear()
        page = c.get("/login")
        r = c.post("/login", data={"username": name, "password": "Role-Test-Password-123!", "csrf_token": csrf(page)},
                   follow_redirects=False)
        assert r.status_code == 303
        if expect_ok:
            token = csrf(c.get("/advances"))
            res = _post(c, token, cap_exception="1", cap_exception_reason="Medical emergency")
            assert res.headers["location"] == "/advances"
        else:
            res = _post(c, "x", cap_exception="1", cap_exception_reason="Medical emergency")
            assert res.status_code in (403, 303)
            with c.test_session_factory() as db:
                assert db.scalars(select(AdvanceRequest).where(AdvanceRequest.created_by == "asst-user")).all() == []


def test_paid_guard_in_a_moved_month_honours_the_exception(advance_client):
    """Paid on 2 Dec, the first deduction month moves from Nov to Dec: the month-moved cap check runs there, and an exception
    request (2000 over the 1250 cap) must still pass it; the same amount without an exception could not even be created."""
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "2000", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        aw.approve_advance(db, r, "u"); db.flush()
        first = aw.mark_advance_paid(db, r, "u", paid_on=date(2026, 11, 17), today=date(2026, 12, 6),
                                     reason="late payment")
        assert first == date(2026, 12, 1) and r.payroll_month == date(2026, 12, 1) and r.status == "paid"


def test_exception_has_an_upper_limit_100_percent_of_basis(advance_client):
    """Mo, 5 Dec 2026 through Main: the ceiling is 100% of the cap basis (it was 50% on 29 Nov)."""
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        with pytest.raises(aw.CapExceptionError, match="cannot take the month's advances above 5000.00"):
            _create(db, emp, "5000.01", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        db.rollback()
        r = _create(db, emp, "5000.00", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        assert r.cap_exception_over == D("3750.00")
        db.flush()
        with pytest.raises(aw.CapExceptionError):
            _create(db, emp, "0.01", cap_exception=True, cap_exception_reason="Second", actor_role="finance")


def _reserve(db, emp, month, amount, status="approved"):
    db.add(AdvanceRequest(employee_id=emp, request_date=date(2026, 12, 17), payroll_month=month, amount=D(amount), salary_basis=D("5000"),
                          reason="r", status=status, created_by="t", advance_type="regular"))
    db.flush()


def _paid_late(db, r):
    return aw.mark_advance_paid(db, r, "u", paid_on=date(2026, 11, 17), today=date(2026, 12, 6), reason="late payment")


def test_moved_month_rechecks_the_exception_limit(advance_client):
    """Reviewer 3 gap: in the moved deduction month the other regular advances plus this one may not pass 5000.00."""
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "2000", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        aw.approve_advance(db, r, "u"); db.flush()
        _reserve(db, emp, date(2026, 12, 1), "3100")  # 3100 + 2000 > 5000
        with pytest.raises(ValueError, match="deduction month"):
            _paid_late(db, r)
        assert r.status == "approved" and r.payroll_month == date(2026, 11, 1)


def test_moved_month_recomputes_the_part_over_the_cap(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "2000", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        aw.approve_advance(db, r, "u"); db.flush()
        _reserve(db, emp, date(2026, 12, 1), "100")  # 100 + 2000 - 1250 = 850 over, limit 5000 not passed
        _paid_late(db, r)
        assert r.cap_exception and r.cap_exception_over == D("850.00")
        db.flush()
        assert db.scalar(select(AuditLog).where(AuditLog.action == "advance_cap_exception_over_changed")) is not None


def test_flag_is_cleared_when_the_request_fits_in_the_new_month(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "2000", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        aw.approve_advance(db, r, "u"); db.flush()
        r.amount = D("1250"); db.flush()  # exactly the cap: over == 0 must clear the flag too (the stored check needs over > 0)
        _paid_late(db, r)
        assert (r.cap_exception, r.cap_exception_over) == (False, None)
        db.flush()
        assert db.scalar(select(AuditLog).where(AuditLog.action == "advance_cap_exception_cleared")) is not None


def test_approve_rechecks_the_limit_for_a_flagged_request(advance_client):
    c = advance_client; emp = _emp(c)
    with c.test_session_factory() as db:
        r = _create(db, emp, "2000", cap_exception=True, cap_exception_reason="Medical emergency", actor_role="finance")
        _reserve(db, emp, r.payroll_month, "3100")  # another advance reserved after the request was made: 3100 + 2000 > 5000
        with pytest.raises(ValueError, match="limit would be exceeded"):
            aw.approve_advance(db, r, "u")


# ---- the screen (Mo chose option 1, 29 Nov 2026 1:58:45 AM: the tick-box is always visible to the HR manager and the finance manager) ----
import re as _re

ARABIC = _re.compile(r"[\u0600-\u06FF]")


def _login_as(c, name, role):
    with c.test_session_factory() as db:
        db.add(AdminAccount(username=name, password_hash=hash_password("Role-Test-Password-123!"), active=True, role=role))
        db.commit()
    c.cookies.clear()
    page = c.get("/login")
    r = c.post("/login", data={"username": name, "password": "Role-Test-Password-123!", "csrf_token": csrf(page)}, follow_redirects=False)
    assert r.status_code == 303


def test_screen_shows_the_tick_box_and_reason_to_the_hr_manager(advance_client):
    c = advance_client; login(c)
    html = c.get("/advances").text
    assert 'name="cap_exception"' in html and 'name="cap_exception_reason"' in html and "استثناء من الحد المسجل للسلفة" in html
    tag = _re.search(r'<input[^>]*name="cap_exception"[^>]*>', html).group(0)
    assert "checked" not in tag  # never pre-ticked: the manager chooses it per request


def test_screen_shows_the_tick_box_to_finance_always_even_before_any_amount(advance_client):
    c = advance_client; _login_as(c, "fin-screen", "finance")
    html = c.get("/advances").text
    assert 'name="cap_exception"' in html and 'name="cap_exception_reason"' in html


def test_screen_hides_the_exception_from_other_roles(advance_client):
    from app.main import CAP_EXCEPTION_ROLES
    assert set(CAP_EXCEPTION_ROLES) == {"system_admin", "finance"}
    c = advance_client; _login_as(c, "asst-screen", "assistant_manager")
    res = c.get("/advances", follow_redirects=False)
    assert 'name="cap_exception"' not in res.text  # redirected or refused: the page never carries the rows


@pytest.mark.parametrize("lang, needle", [("en", "Exception to the recorded advance limit"), ("zh", "突破预支记录上限的例外")])
def test_screen_labels_are_pure_in_english_and_chinese(advance_client, lang, needle):
    c = advance_client; login(c)
    c.cookies.set("my_hr_language", lang)
    html = c.get("/advances").text
    assert needle in html
    start = html.index('name="cap_exception"')
    block = _re.sub(r"<[^>]+>", " ", html[start - 200:start + 900])
    assert not ARABIC.search(block), block


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_the_specific_error_text_is_pure(advance_client, lang):
    c = advance_client; login(c)
    c.cookies.set("my_hr_language", lang)
    html = c.get("/advances?error=cap_exception").text
    notice = html[html.index('class="notice error"'):][:900]
    assert not ARABIC.search(_re.sub(r"<[^>]+>", " ", notice)), notice


def test_screen_post_with_the_tick_box_and_reason_creates_the_exception(advance_client):
    c = advance_client; login(c); token = csrf(c.get("/advances"))
    res = _post(c, token, cap_exception="1", cap_exception_reason="Medical emergency")
    assert res.headers["location"] == "/advances"
    ticked_without_reason = _post(c, token, cap_exception="1", cap_exception_reason="", amount="2100.00")
    assert "error=cap_exception" in ticked_without_reason.headers["location"]
