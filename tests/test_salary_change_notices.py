"""Salary change notices (Mo, 30 Nov 2026, option 1): a finance device sends a salary edit as one notice record; main applies it
with history and audit, stamps it, and answers; the HR manager and finance manager see notices, the assistant never.
Synthetic data only. PostgreSQL, one outer transaction rolled back (the change log is append-only)."""
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import sync_visibility as sv
from app.main import app, templates
from app.models import AuditLog, Employee, EmployeeChange, SalaryChangeNotice, SyncChangeLog
from app.open_month import today_cairo
from app.salary_notice_routes import register_salary_notice_routes
from app.salary_notices import add_notice, problem_message, unseen_count
from app.sync_apply_writer import NOTICES, may_edit, precheck
from tests.test_sync_step3_refused_list import _login, lst  # noqa: F401,F811
from tests.test_sync_stage4_push import Dev, env, push  # noqa: F401,F811


def notice_session(env, device, *, salary="5500.00", when=None, reason="annual raise", emp_uid=None, extra=()):
    d, u = Dev(device), str(uuid.uuid4())
    when = when or today_cairo()
    rows = [d.row("create", NOTICES, u)]
    for f, v in (("employee_uid", emp_uid or env.emp_uid), ("new_salary", Decimal(salary)), ("effective_date", when),
                 ("reason", reason), ("actor_role", "finance"), ("actor_label", "someone"), ("status", "pending"), *extra):
        rows.append(d.row("set", NOTICES, u, f, None, v))
    return d, u, rows


def emp(env):
    with env.factory() as db:
        return db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()


def test_a_finance_device_edit_is_applied_stamped_and_answered(env):
    _, u, rows = notice_session(env, env.fin)
    r = push(env, env.fin, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    with env.factory() as db:
        e = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        assert e.basic_salary == Decimal("5500.00")
        ch = db.scalars(select(EmployeeChange).where(EmployeeChange.employee_id == e.id,
                                                     EmployeeChange.field_name == "basic_salary")).one()
        assert (ch.old_value, ch.new_value, ch.reason, ch.effective_date) == ("5000.00", "5500.00", "annual raise", today_cairo())
        assert db.scalar(select(AuditLog).where(AuditLog.entity_id == str(e.id), AuditLog.action == "employee_updated"))
        n = db.scalars(select(SalaryChangeNotice).where(SalaryChangeNotice.sync_uid == u)).one()
        # the device said "someone" / "pending": main keeps its own values
        assert (n.old_salary, n.new_salary, n.actor_role, n.actor_label, n.status) == (
            Decimal("5000.00"), Decimal("5500.00"), "finance", env.fin, "applied")
        main_rows = db.execute(select(SyncChangeLog.entity, SyncChangeLog.field, SyncChangeLog.new_value).where(
            SyncChangeLog.origin_device_id == "main-hook", SyncChangeLog.main_seq.is_not(None))).all()
    fields = {(e_, f) for e_, f, _ in main_rows}
    assert ("employees", "basic_salary") in fields and (NOTICES, "old_salary") in fields
    assert (NOTICES, "status") in fields and (NOTICES, "actor_label") in fields


@pytest.mark.parametrize("kw,reason", [
    (dict(when=date.today() + timedelta(days=3)), "salary_notice_date_in_future"),
    (dict(when=date(2023, 12, 31)), "salary_notice_date_before_hire"),
    (dict(when=date(2025, 1, 10)), "salary_notice_month_closed"),
    (dict(salary="5000.00"), "salary_notice_no_change"),
    (dict(salary="5500.555"), "salary_notice_amount_invalid"),
    (dict(reason=" padded "), "salary_notice_reason_invalid"),
])
def test_the_screens_rules_apply_to_a_device_edit(env, kw, reason):
    _, _, rows = notice_session(env, env.fin, **kw)
    r = push(env, env.fin, rows)
    assert r.status_code == 422 and r.json()["reason"] == reason, r.text
    assert emp(env).basic_salary == Decimal("5000.00")


def test_only_a_finance_device_may_send_a_notice_and_nobody_edits_one_later(env):
    for dev in (env.asst, env.adm):
        _, _, rows = notice_session(env, dev)
        r = push(env, dev, rows)
        assert r.json()["outcome"] != "applied" and emp(env).basic_salary == Decimal("5000.00"), r.text
    _, u, rows = notice_session(env, env.fin)
    assert push(env, env.fin, rows).status_code == 200
    d = Dev(env.fin)
    d.counter, d.prev = 0, None
    assert not may_edit("finance", "employees", "basic_salary")
    assert may_edit("finance", NOTICES, "reason") and not may_edit("system_admin", NOTICES, "reason")
    assert not may_edit("assistant_manager", NOTICES, "reason") and not may_edit("finance", NOTICES, "old_salary")
    edit = [dict(op="set", entity=NOTICES, uid=u, field="reason", origin_counter=1, new_value=None)]
    assert precheck("finance", edit)["reason"] == "salary_notice_not_editable"


def test_a_bare_salary_set_from_a_finance_device_is_still_refused(env):
    d = Dev(env.fin)
    r = push(env, env.fin, [d.row("set", "employees", env.emp_uid, "basic_salary", Decimal("5000"), Decimal("9000"))])
    assert r.status_code == 422 and emp(env).basic_salary == Decimal("5000.00")


def test_the_assistant_never_reads_notices_and_the_read_marks_never_sync():
    assert sv.visible_columns(NOTICES, sv.ROLE_ASSISTANT) == frozenset()
    for role in (sv.ROLE_ADMIN, sv.ROLE_FINANCE):
        cols = sv.visible_columns(NOTICES, role)
        assert {"new_salary", "old_salary", "effective_date", "reason"} <= cols
        assert not cols & {"hr_seen_at", "hr_seen_by", "finance_seen_at", "finance_seen_by"}


@pytest.fixture()
def screens(lst):  # noqa: F811
    before = len(app.router.routes)
    lst.screen_settings = SimpleNamespace(sync_enabled=True, sync_device_role="main")
    register_salary_notice_routes(app, templates, lst.screen_settings)
    added = app.router.routes[before:]
    # These routes go first so they read screen_settings. Routes registered at import time read whichever settings object
    # existed then, and a test that reloads app.main (test_routes_security) leaves that object different from app.main.settings.
    del app.router.routes[before:]
    app.router.routes[0:0] = added
    try:
        yield lst
    finally:
        for route in added:
            app.router.routes.remove(route)


def _token(c, path="/salary-notices"):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text).group(1)


def test_notice_for_the_other_manager_badge_and_read_mark(screens):
    env = screens
    with env.factory() as db:
        e = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        n = add_notice(db, e, Decimal("5000"), Decimal("5200"), today_cairo(), "correction", actor_role="system_admin",
                       actor_label="boss", status="applied")
        uid = n.sync_uid
        db.commit()
        assert unseen_count(db, "finance") == 1 and unseen_count(db, "system_admin") == 0 and unseen_count(db, "assistant_manager") == 0
    with TestClient(app) as c:
        _login(c, env.fin_user)
        page = c.get("/salary-notices").text
        assert "5000" in page and "5200" in page and "correction" in page
        assert c.post(f"/salary-notices/{uid}/seen", data={"csrf_token": "x"}).status_code == 403   # csrf
        r = c.post(f"/salary-notices/{uid}/seen", data={"csrf_token": _token(c)}, follow_redirects=False)
        assert r.status_code == 303
    with env.factory() as db:
        assert unseen_count(db, "finance") == 0
        n = db.scalars(select(SalaryChangeNotice).where(SalaryChangeNotice.sync_uid == uid)).one()
        assert n.finance_seen_by == env.fin_user and n.hr_seen_at is None


def test_the_assistant_gets_403_and_the_hr_manager_cannot_post_the_finance_form(screens):
    env = screens
    with TestClient(app) as c:
        _login(c, env.asst_user)
        assert c.get("/salary-notices").status_code == 403
    with TestClient(app) as c:
        _login(c, env.admin)
        assert c.get("/salary-notices").status_code == 200
        r = c.post("/salary-notices/new", data={"csrf_token": _token(c), "employee_id": 1, "new_salary": "1",
                                                "effective_date": today_cairo().isoformat(), "reason": "x"})
        assert r.status_code == 403


def test_finance_form_on_main_applies_at_once_and_on_a_device_only_saves_a_pending_notice(screens, monkeypatch):
    env = screens
    with TestClient(app) as c:
        _login(c, env.fin_user)
        with env.factory() as db:
            eid = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one().id
        # Main, 9 Dec 2026: a notice on the same effective day as an applied change is refused, so the main edit here is
        # dated two days back and the device's notice carries today.
        form = dict(employee_id=eid, new_salary="5300", effective_date=(today_cairo() - timedelta(days=2)).isoformat(),
                    reason="raise")
        bad = c.post("/salary-notices/new", data={**form, "new_salary": "x", "csrf_token": _token(c)})
        assert bad.status_code == 400
        ok = c.post("/salary-notices/new", data={**form, "csrf_token": _token(c)}, follow_redirects=False)
        assert ok.status_code == 303 and emp(env).basic_salary == Decimal("5300.00")
    monkeypatch.setattr(env.screen_settings, "sync_device_role", "secondary")   # the same computer, now a finance device
    with TestClient(app) as c:
        _login(c, env.fin_user)
        same_day = c.post("/salary-notices/new",
                          data={**form, "new_salary": "5350", "reason": "same day", "csrf_token": _token(c)},
                          follow_redirects=False)
        # It pinned a 400 with "بنفس تاريخ السريان" and the newest applied date under it. That refusal is reverted
        # (source: none, behaviour inherited from 5f7cd790^), so a notice on the same effective day is saved as pending
        # like any other and main answers it.
        assert same_day.status_code == 303 and "done=pending" in same_day.headers["location"]
        r = c.post("/salary-notices/new", data={**form, "new_salary": "5400", "reason": "device raise",
                                                "effective_date": today_cairo().isoformat(), "csrf_token": _token(c)},
                   follow_redirects=False)
        assert r.status_code == 303 and "done=pending" in r.headers["location"]
        assert "بانتظار المزامنة" in c.get("/salary-notices").text
    assert emp(env).basic_salary == Decimal("5300.00")   # the salary changes only when main answers
    with env.factory() as db:
        n = db.scalars(select(SalaryChangeNotice).where(SalaryChangeNotice.reason == "device raise")).one()
        assert (n.status, n.old_salary, n.new_salary, n.actor_role) == ("pending", None, Decimal("5400"), "finance")


from tests.test_salary_change_closed_month import _post, client  # noqa: E402,F401,F811


def test_the_hr_managers_edit_screen_writes_a_notice_only_when_the_salary_changes(client):  # noqa: F811
    r = _post(client, basic_salary="5000", position="P2")   # position only
    assert r.status_code == 303
    with client.factory() as db:
        assert db.scalar(select(SalaryChangeNotice)) is None
    r = _post(client, basic_salary="6000", reason="synthetic raise")
    assert r.status_code == 303
    with client.factory() as db:
        n = db.scalars(select(SalaryChangeNotice)).one()
        assert (n.old_salary, n.new_salary, n.actor_role, n.actor_label, n.status, n.reason) == (
            Decimal("5000.00"), Decimal("6000.00"), "system_admin", "sal-admin", "applied", "synthetic raise")
        assert unseen_count(db, "finance") == 1 and unseen_count(db, "system_admin") == 0


def test_a_finance_device_edits_employee_fields_like_hr_and_salary_still_goes_through_a_notice(env):
    """Parity (Mo, 3 Dec 2026 22:58:13, relayed by Main): a finance device writes like the HR device. Salary still travels
    as one notice record, never as a direct set."""
    assert may_edit("finance", "employees", "full_name") is True
    assert may_edit("finance", "employees", "phone") is True
    assert may_edit("finance", "employees", "basic_salary") is False
    assert may_edit("finance", NOTICES, "new_salary") is True
    d = Dev(env.fin)
    r = push(env, env.fin, [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "New Name")])
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    with env.factory() as db:
        e = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        assert e.full_name == "New Name"


def test_a_missing_effective_date_or_hire_date_is_named_not_crashed():
    """reviewer3 M9, 9 Dec 2026: when=None and hire_date=None raised TypeError out of the comparisons."""
    from app.salary_notices import salary_change_problem
    employee = SimpleNamespace(hire_date=None, status="active", basic_salary=Decimal("6000"))
    assert salary_change_problem(None, employee, Decimal("6100"), "raise", None) == "date_invalid"
    assert salary_change_problem(None, employee, Decimal("6100"), "raise", date(2026, 12, 1)) == "employee_incomplete"


def test_an_amount_outside_the_printable_range_is_named_not_crashed():
    """SAL-1, Claude review through Main, 9 Dec 2026: the two-decimal check ran before the range check, so
    Decimal("1E+40"), Decimal("1e400") and a 29-digit entry made quantize() raise InvalidOperation and the request
    answered 500 instead of saying the amount is invalid."""
    from app.salary_notices import salary_change_problem
    # id=None keeps later_salary_change_date from reaching the database for the two ordinary cases below.
    employee = SimpleNamespace(id=None, hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("6000"))
    when = date(2026, 12, 1)
    for bad in (Decimal("1E+40"), Decimal("1e400"), Decimal("12345678901234567890123456789"),
                Decimal("6100.005"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")):
        assert salary_change_problem(None, employee, bad, "raise", when) == "amount_invalid", bad
    # The ordinary cases still pass and still fail where they did before.
    assert salary_change_problem(None, employee, Decimal("6100.50"), "raise", when) is None
    assert salary_change_problem(None, employee, Decimal("9999999999"), "raise", when) is None   # the bound itself
    assert salary_change_problem(None, employee, Decimal("10000000000"), "raise", when) == "amount_invalid"


def test_a_salary_notice_older_than_an_applied_change_is_applied_again(env):
    """It pinned a refusal: an effective date older than the newest applied change came back refused and the salary
    stayed at main's figure. The refusal is reverted (source: none, behaviour inherited from 5f7cd790^), so the notice
    is applied again and the older figure wins - which is the behaviour the conflict list has to catch, not this
    screen."""
    with env.factory() as db:
        e = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        db.add(EmployeeChange(employee_id=e.id, field_name="basic_salary", old_value="5000.00",
                              new_value="5400.00", effective_date=date(2026, 12, 8), reason="newer change on main"))
        e.basic_salary = Decimal("5400.00")
        db.commit()
    _, u, rows = notice_session(env, env.fin, salary="5200.00", when=date(2026, 12, 2))
    r = push(env, env.fin, rows)
    assert r.status_code in (200, 202), r.text
    assert r.json().get("outcome") == "applied"
    with env.factory() as db:
        assert db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one().basic_salary == Decimal("5200.00")


def test_a_salary_notice_on_the_same_effective_day_as_an_applied_change_is_applied_again(env):
    """It pinned the same-day refusal added on top of the older-date one. Both are reverted (source: none, behaviour
    inherited from 5f7cd790^): the same effective day is accepted here, and a newer date is still a normal raise."""
    with env.factory() as db:
        e = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        db.add(EmployeeChange(employee_id=e.id, field_name="basic_salary", old_value="5000.00",
                              new_value="5400.00", effective_date=date(2026, 12, 8), reason="newer change on main"))
        e.basic_salary = Decimal("5400.00")
        db.commit()
    _, u, rows = notice_session(env, env.fin, salary="5500.00", when=date(2026, 12, 8))
    r = push(env, env.fin, rows)
    assert r.status_code in (200, 202) and r.json().get("outcome") == "applied", r.text
    with env.factory() as db:
        assert db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one().basic_salary == Decimal("5500.00")
    with env.factory() as db:
        assert db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one().basic_salary == Decimal("5500.00")


def test_a_newer_effective_date_is_a_normal_raise_on_the_device(env):
    """The second half of the same-day test, on its own environment: once a notice has been applied the device's
    session is spent (`session_not_acceptable` on a reuse), so a newer date needs its own push session."""
    with env.factory() as db:
        e = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        db.add(EmployeeChange(employee_id=e.id, field_name="basic_salary", old_value="5000.00",
                              new_value="5400.00", effective_date=date(2026, 12, 8), reason="newer change on main"))
        e.basic_salary = Decimal("5400.00")
        db.commit()
    _, u, rows = notice_session(env, env.fin, salary="5600.00", when=date(2026, 12, 9))
    assert push(env, env.fin, rows).json()["outcome"] == "applied"
    with env.factory() as db:
        assert db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one().basic_salary == Decimal("5600.00")
