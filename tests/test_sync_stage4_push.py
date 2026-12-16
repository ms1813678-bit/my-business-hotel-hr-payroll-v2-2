"""Sync stage 4b: POST /sync/push. One session, one transaction; edit policy; narrow v1; no double journaling.

Runs on PostgreSQL inside one outer transaction that is rolled back (the change log is append-only).
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app import sync_journal_hook as hook
from app.db import get_db
from app.main import app
from app.models import (Department, Employee, LeaveRecord, LeaveType, PayrollRun, SyncChangeLog, SyncConflict,
                        SyncDeviceState, SyncRefusedPush, SyncReturnedSession, SystemSetting)
from app.sync_apply_writer import may_edit, precheck
from app.sync_change_log import GENESIS_HASH, _encode, canonical_time, row_hash
from app.sync_device_auth import hash_token
from app.sync_push_routes import epoch_number, register_sync_push_routes

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def test_off_by_default_and_registered_only_when_enabled():
    paths = {getattr(r, "path", None) for r in app.router.routes}
    assert "/sync/push" not in paths
    off, on = FastAPI(), FastAPI()
    assert register_sync_push_routes(off, enabled=False) is False
    assert register_sync_push_routes(on, enabled=True) is True


@pytest.fixture()
def env(monkeypatch):
    from app.db import engine
    conn = engine.connect()
    outer = conn.begin()
    factory = sessionmaker(bind=conn, autoflush=False, autocommit=False, join_transaction_mode="create_savepoint")
    hook.install(factory, "main-hook")      # the stage 2 hook is ON: applied rows must not be journaled again
    tag = uuid.uuid4().hex[:6]
    env = SimpleNamespace(factory=factory, asst="asst-" + tag, fin="fin-" + tag, adm="adm-" + tag, tag=tag)
    with factory() as db:
        # An approved or closed payroll run another file left in this session decides which month a device's leave entry
        # is placed in, so three tests in this file failed on state they never created (16 Dec 2026). The delete lives
        # in the fixture's own transaction and is rolled back with it, so nothing another file wrote is lost.
        from sqlalchemy import delete
        db.execute(delete(PayrollRun))
        for dev, role in ((env.asst, "assistant_manager"), (env.fin, "finance"), (env.adm, "system_admin")):
            db.add(SyncDeviceState(device_id=dev, role=role, credential_hash=hash_token("tok-" + dev)))
        dept = Department(name="dept-" + tag)
        db.add(dept)
        db.flush()
        emp = Employee(code="E" + tag, full_name="Ann", department_id=dept.id, position="clerk",
                       hire_date=date(2024, 1, 1), basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        lt = LeaveType(code="lt-" + tag, name_ar="ا", name_en="x")
        db.add_all([emp, lt])
        db.flush()
        env.emp_uid, env.lt_uid, env.dept_uid = emp.sync_uid, lt.sync_uid, dept.sync_uid
        db.commit()
    env.hook_rows_before = None

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    before = len(app.router.routes)
    register_sync_push_routes(app, enabled=True, main_device_id="main-hook")
    try:
        yield env
    finally:
        del app.router.routes[before:]
        app.dependency_overrides.clear()
        hook.uninstall(factory)
        outer.rollback()
        conn.close()


class Dev:
    """Builds a valid hash chain for one device, like the device's own change log would."""

    def __init__(self, device):
        self.device, self.counter, self.prev = device, 0, GENESIS_HASH

    def row(self, op, entity, uid, field="*", old=None, new=None, epoch=None, tamper=False):
        self.counter += 1
        o = _encode(entity, uid, field, old) if op == "set" else None
        n = _encode(entity, uid, field, new) if op == "set" else None
        when = canonical_time(T0)
        h = row_hash(self.prev, self.device, self.counter, op, entity, uid, field, o, n, when, epoch)
        r = dict(origin_device_id=self.device, origin_counter=self.counter, prev_hash=self.prev,
                 row_hash=("0" * 64 if tamper else h), op=op, entity=entity, uid=uid, field=field,
                 old_value=o, new_value=n, local_time=when, restore_epoch=epoch)
        self.prev = h
        return r


def push(env, device, rows, **over):
    body = dict(protocol_version=1, device_epoch=None, device_last_synced_counter=0, rows=rows)
    body.update(over)
    with TestClient(app) as c:
        return c.post("/sync/push", json=body, headers={"X-Sync-Device": device,
                                                        "Authorization": "Bearer tok-" + device})


def leave_session(env, device, status="draft", days=2, reason="r", charged=None, start=date(2026, 3, 1), dev=None):
    d, u = (dev if dev is not None else Dev(device)), str(uuid.uuid4())
    rows = [d.row("create", "leave_records", u)]
    for f, v in (("employee_uid", env.emp_uid), ("leave_type_uid", env.lt_uid), ("start_date", start),
                 ("end_date", start + timedelta(days=days - 1)), ("calendar_days", days),
                 ("charged_days", Decimal(days if charged is None else charged)),
                 ("reason", reason), ("status", status), ("created_by", "asst")):
        rows.append(d.row("set", "leave_records", u, f, None, v))
    return d, u, rows


def count(env, model, *where):
    with env.factory() as db:
        return db.scalar(select(func.count()).select_from(model).where(*where))


def leave(env, uid):
    with env.factory() as db:
        return db.scalars(select(LeaveRecord).where(LeaveRecord.sync_uid == uid)).one_or_none()


def test_a_fault_in_the_writer_is_a_server_error_not_a_refused_session(env, monkeypatch):
    """A programming error must surface as a fault, not as "this session is not acceptable" (16 Dec 2026).

    The old handler caught every ValueError, so a wrong unpack inside the writer reached the device as a refusal it
    could only retry, and no log line said a bug had happened.
    """
    _d, u, rows = leave_session(env, env.asst)

    def boom(*_a, **_k):
        raise ValueError("a fault in the writer, not a bad session")

    monkeypatch.setattr("app.sync_push_routes.apply_op", boom)
    body = dict(protocol_version=1, device_epoch=None, device_last_synced_counter=0, rows=rows)
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/sync/push", json=body, headers={"X-Sync-Device": env.asst,
                                                     "Authorization": "Bearer tok-" + env.asst})
    assert r.status_code == 500, r.text
    assert "reference" in r.json()                    # the generic sentence plus a log reference, never the message
    assert "a fault in the writer" not in r.text
    assert leave(env, u) is None                      # nothing applied
    with env.factory() as db:
        assert db.scalar(select(func.count()).select_from(SyncRefusedPush)) == 0


def test_requires_a_device_token(env):
    with TestClient(app) as c:
        assert c.post("/sync/push", json={}).status_code == 401
        assert c.post("/sync/push", json={"protocol_version": 1, "device_last_synced_counter": 0, "rows": []},
                      headers={"X-Sync-Device": env.asst, "Authorization": "Bearer nope"}).status_code == 401


def test_assistant_creates_a_draft_leave_and_it_is_not_journaled_twice(env):
    d, u, rows = leave_session(env, env.asst)
    hook_rows = count(env, SyncChangeLog, SyncChangeLog.origin_device_id == "main-hook")   # from seeding the fixture
    assert hook_rows > 0                                                                     # the hook really is on
    r = push(env, env.asst, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "applied" and r.json()["last_counter"] == len(rows)
    rec = leave(env, u)
    assert rec is not None and rec.status == "draft" and rec.calendar_days == 2 and rec.charged_days == Decimal("2")
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.asst) == len(rows)
    # no echo of the device rows; the one main row is main's own answer for created_by (main stamps authorship)
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == "main-hook") == hook_rows + 1
    with env.factory() as db:
        seqs = db.scalars(select(SyncChangeLog.main_seq).where(SyncChangeLog.origin_device_id == env.asst)).all()
        assert all(s is not None for s in seqs)


def test_resending_the_same_session_changes_nothing(env):
    d, u, rows = leave_session(env, env.asst)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    again = push(env, env.asst, rows)
    assert again.status_code == 200 and again.json()["outcome"] == "applied"
    assert count(env, LeaveRecord, LeaveRecord.sync_uid == u) == 1
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.asst) == len(rows)


def test_next_session_continues_the_chain_and_edits_the_draft(env):
    d, u, rows = leave_session(env, env.asst)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    more = [d.row("set", "leave_records", u, "reason", "r", "new reason")]
    r = push(env, env.asst, more, device_last_synced_counter=len(rows))
    assert r.json()["outcome"] == "applied" and leave(env, u).reason == "new reason"


def test_admin_device_edits_an_employee_field(env):
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Anna")])
    assert r.json()["outcome"] == "applied"
    with env.factory() as db:
        assert db.scalars(select(Employee.full_name).where(Employee.sync_uid == env.emp_uid)).one() == "Anna"


def test_stale_base_value_is_a_conflict_and_the_row_is_not_changed(env):
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name", "Stranger", "Anna")])
    body = r.json()
    assert body["outcome"] == "applied" and body["conflicts"] == 1
    with env.factory() as db:
        assert db.scalars(select(Employee.full_name).where(Employee.sync_uid == env.emp_uid)).one() == "Ann"
        c = db.scalars(select(SyncConflict).where(SyncConflict.device_id == env.adm)).one()
        assert c.reason == "same_field_changed" and c.status == "pending"


def test_finance_device_writes_like_hr_and_the_main_only_field_is_still_returned(env):
    """Parity (Mo, 3 Dec 2026 22:58:13): the finance device is not read-only. Position stays main-device-only (Q4)."""
    d = Dev(env.fin)
    rows = [d.row("set", "employees", env.emp_uid, "position", "clerk", "boss")]
    r = push(env, env.fin, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "returned" and r.json()["reason"] == "not_editable"
    assert "boss" not in r.text
    assert count(env, SyncReturnedSession, SyncReturnedSession.device_id == env.fin) == 1
    with env.factory() as db:
        assert db.scalars(select(Employee.position).where(Employee.sync_uid == env.emp_uid)).one() == "clerk"
    blocked = push(env, env.fin, rows)
    assert blocked.status_code == 409 and blocked.json()["reason"] == "returned_pending"


def test_finance_device_edits_an_employee_field_like_hr(env):
    d = Dev(env.fin)
    r = push(env, env.fin, [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Finance Name")])
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    with env.factory() as db:
        assert db.scalars(select(Employee.full_name).where(Employee.sync_uid == env.emp_uid)).one() == "Finance Name"


def test_assistant_cannot_edit_employees_or_departments(env):
    d = Dev(env.asst)
    r = push(env, env.asst, [d.row("set", "employees", env.emp_uid, "position", "clerk", "boss")])
    assert r.status_code == 422 and r.json()["reason"] == "employee_edit_not_allowed"   # 4c: refused by name, was returned
    d2 = Dev(env.adm)
    ok = push(env, env.adm, [d2.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "renamed")])
    assert ok.json()["outcome"] == "applied"


@pytest.mark.parametrize("maker,reason", [
    # This table used to carry a delete row pinning delete_not_supported_yet: no device delete was accepted at all.
    # A delete is accepted now, and one for a record main does not have is a no-op rather than a refusal
    # (9 Dec 2026), so that row lives in its own test below.
    (lambda e, d: d.row("create", "employees", str(uuid.uuid4())), "employee_create_not_supported_yet"),
    (lambda e, d: d.row("set", "employees", e.emp_uid, "basic_salary", Decimal("5000"), Decimal("9000")),
     "salary_needs_effective_date_and_reason"),
    (lambda e, d: d.row("set", "leave_records", str(uuid.uuid4()), "status", "draft", "confirmed"),
     "leave_status_not_draft"),
])
def test_not_yet_changes_are_refused_by_name_and_nothing_is_applied(env, maker, reason):
    d = Dev(env.adm)
    r = push(env, env.adm, [maker(env, d)])
    assert r.status_code == 422 and r.json()["reason"] == reason and r.json()["origin_counter"] == 1
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == 0
    with env.factory() as db:
        assert db.get(SyncDeviceState, env.adm).last_counter_received == 0


def test_a_delete_for_a_record_main_does_not_have_is_a_no_op_not_a_conflict(env):
    """9 Dec 2026: a delete for a record main never had is not an error and not a conflict - the row is consumed,
    the device's counter chain continues, and nothing is created. Nothing needs to travel either: a record main never
    had was never exported, so no other device holds it."""
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("delete", "leave_records", str(uuid.uuid4()))])
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    assert r.json()["conflicts"] == 0
    assert count(env, SyncConflict) == 0
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == 1   # consumed, so the chain has no gap
    with env.factory() as db:
        assert db.get(SyncDeviceState, env.adm).last_counter_received == 1


def test_a_second_delete_of_the_same_record_is_consumed_without_a_conflict(env):
    d, u, rows = leave_session(env, env.adm)
    assert push(env, env.adm, rows).json()["outcome"] == "applied"
    gone = push(env, env.adm, [d.row("delete", "leave_records", u)], device_last_synced_counter=len(rows))
    assert gone.status_code == 200 and gone.json()["outcome"] == "applied", gone.text
    assert leave(env, u) is None
    again = push(env, env.adm, [d.row("delete", "leave_records", u)], device_last_synced_counter=len(rows) + 1)
    assert again.status_code == 200 and again.json()["outcome"] == "applied" and again.json()["conflicts"] == 0
    assert count(env, SyncConflict) == 0


def test_confirmed_leave_on_main_cannot_be_edited_from_a_device(env):
    d, u, rows = leave_session(env, env.adm)
    assert push(env, env.adm, rows).json()["outcome"] == "applied"
    with env.factory() as db:
        db.scalars(select(LeaveRecord).where(LeaveRecord.sync_uid == u)).one().status = "confirmed"
        db.commit()
    more = [d.row("set", "leave_records", u, "reason", "r", "changed")]
    r = push(env, env.adm, more, device_last_synced_counter=len(rows))
    assert r.status_code == 422 and r.json()["reason"] == "leave_not_draft_on_main"
    assert leave(env, u).reason == "r"


def test_incomplete_new_record_is_refused_and_nothing_stays(env):
    d, u, rows = leave_session(env, env.asst)
    r = push(env, env.asst, rows[:4])      # create + three fields only
    assert r.status_code == 422 and r.json()["reason"] == "incomplete_record"
    assert leave(env, u) is None and count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.asst) == 0


def test_a_bad_value_in_the_last_row_undoes_the_whole_session(env):
    d, u, rows = leave_session(env, env.asst, days=0)       # calendar_days 0 breaks a database check
    r = push(env, env.asst, rows)
    assert r.status_code in (409, 422) and r.json()["outcome"] == "refused"
    assert leave(env, u) is None and count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.asst) == 0


def test_unknown_parent_uid_is_refused(env):
    d, u, rows = leave_session(env, env.asst)
    env.emp_uid = str(uuid.uuid4())
    d, u, rows = leave_session(env, env.asst)
    r = push(env, env.asst, rows)
    assert r.status_code == 422 and leave(env, u) is None


def test_wrong_value_type_is_refused(env):
    d, u, rows = leave_session(env, env.asst)
    bad = Dev(env.asst)
    u2 = str(uuid.uuid4())
    rows2 = [bad.row("create", "leave_records", u2), bad.row("set", "leave_records", u2, "calendar_days", None, "two")]
    r = push(env, env.asst, rows2)
    assert r.status_code == 422 and r.json()["reason"] in ("wrong_value_type", "session_not_acceptable")


def test_broken_chain_is_refused_whole(env):
    d, u, rows = leave_session(env, env.asst)
    d2 = Dev(env.asst)
    bad = [d2.row("create", "leave_records", u), d2.row("set", "leave_records", u, "reason", None, "x", tamper=True)]
    r = push(env, env.asst, bad)
    assert r.status_code == 422 and r.json()["reason"] == "session_not_acceptable"
    gap = [rows[1]]                                           # counter 2 first: a gap
    assert push(env, env.asst, gap).status_code == 422
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.asst) == 0


def test_rows_of_another_device_are_refused(env):
    d = Dev(env.adm)                                           # signed as admin device but sent by the assistant
    r = push(env, env.asst, [d.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "x")])
    assert r.status_code == 422


def test_restore_epoch_rules(env):
    with env.factory() as db:
        db.add(SystemSetting(key="restore_epoch", value="1764331200-ab12cd", updated_by="t"))
        db.commit()
    d, u, rows = leave_session(env, env.asst)
    same = push(env, env.asst, rows, device_epoch="1764331200-ab12cd")
    assert same.json()["outcome"] == "applied"
    d2, u2, rows2 = leave_session(env, env.fin)
    older = push(env, env.adm, [Dev(env.adm).row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "q")],
                 device_epoch="1700000000-aaaaaa")
    assert older.status_code == 409 and older.json()["reason"] == "device_epoch_older_decision_needed"
    newer = push(env, env.adm, [Dev(env.adm).row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "q")],
                 device_epoch="1800000000-aaaaaa")
    assert newer.status_code == 409 and newer.json()["reason"] == "device_epoch_newer"
    none = push(env, env.adm, [Dev(env.adm).row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "q")])
    assert none.status_code == 409
    twin = push(env, env.adm, [Dev(env.adm).row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "q")],
                device_epoch="1764331200-ffffff")
    assert twin.status_code == 409 and twin.json()["reason"] == "epoch_mismatch"


def test_device_claiming_a_counter_main_never_saw_is_refused(env):
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "q")],
             device_last_synced_counter=5)
    assert r.status_code == 409 and r.json()["reason"] == "device_counter_ahead"


def test_wrong_protocol_version_and_oversize_are_refused(env):
    d = Dev(env.adm)
    row = d.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "q")
    assert push(env, env.adm, [row], protocol_version=2).status_code == 409
    assert push(env, env.adm, [row] * 1001).status_code == 422


def test_pull_after_push_gives_the_change_to_other_devices_but_not_back(env):
    from app.sync_pull_routes import register_sync_pull_routes
    before = len(app.router.routes)
    register_sync_pull_routes(app, enabled=True, main_device_id="main-hook")
    try:
        d, u, rows = leave_session(env, env.asst)
        assert push(env, env.asst, rows).json()["outcome"] == "applied"
        with env.factory() as db:
            # since=0 asks main for the baseline snapshot of every replicated row by design, so the window below must not
            # be 0: on a freshly migrated database this record's own row was main_seq 1, the pull took the baseline path
            # and the device got the whole record back - correct product behaviour, a test that pinned the wrong window
            # (CI, 16 Dec 2026). Writing the baseline first makes the log look like the one a real device pulls from.
            # One main-origin row, so the log is not empty and the window below is not 0: since=0 asks main for the
            # baseline snapshot of every replicated row by design, and on a freshly migrated database this record's own
            # row was main_seq 1, so the pull took that path and the device got the whole record back (CI, 16 Dec 2026).
            from app.sync_change_log import record_change, stamp_main_seq
            stamp_main_seq(db, [record_change(db, device_id="main-hook", entity="departments", uid=env.dept_uid,
                                              field="name", old="warm-up", new="warm-up", restore_epoch=None)])
            db.commit()
            # Read the sequence of THIS record's own stamped row instead of the global maximum: the global maximum is a
            # number another test can move between reading it and pulling, and this test then fails on a window it did
            # not create (reviewer saw it once in a four-way run, 16 Dec 2026).
            first = db.scalar(select(func.min(SyncChangeLog.main_seq)).where(SyncChangeLog.uid == u)) or 0
            base = max(1, first - 1)
        with TestClient(app) as c:
            fin = c.get(f"/sync/pull?since={base}", headers={"X-Sync-Device": env.fin, "Authorization": "Bearer tok-" + env.fin}).json()
            own = c.get(f"/sync/pull?since={base}", headers={"X-Sync-Device": env.asst, "Authorization": "Bearer tok-" + env.asst}).json()
    finally:
        del app.router.routes[before:]
    assert {r["uid"] for r in fin["rows"]} >= {u}
    assert not any(r["uid"] == u and r["origin_device_id"] == env.asst for r in own["rows"])   # not its own rows back
    assert [r["field"] for r in own["rows"] if r["uid"] == u] == ["created_by"]                # only main's answer


def test_policy_table():
    # Parity (Mo, 3 Dec 2026 22:58:13): the finance device writes what a finance account writes on the
    # main machine, so it matches the admin device on every synced field. Only the device-level main-only fields stay out.
    assert may_edit("finance", "employees", "full_name") and may_edit("finance", "leave_records", "reason")
    assert may_edit("finance", "departments", "name") and may_edit("finance", "leave_types", "name_ar")
    assert not may_edit("finance", "employees", "basic_salary") and not may_edit("finance", "employees", "position")
    assert may_edit("assistant_manager", "leave_records", "reason") and not may_edit("assistant_manager", "employees", "position")
    assert not may_edit("assistant_manager", "leave_records", "confirmed_by")
    assert may_edit("system_admin", "employees", "full_name")
    assert not may_edit("system_admin", "employees", "basic_salary")
    # Q4 (Mo, 29 Nov 2026): position, department and daily hours are main-only from every device
    assert not may_edit("system_admin", "employees", "position")
    assert not may_edit("system_admin", "employees", "department_uid")
    assert not may_edit("system_admin", "employees", "daily_hours")
    # Unchanged: may_edit judges a marker by what the role may CREATE. A delete is judged by what the role may SEE, in
    # plan_session, so the assistant may delete a department and never a salary notice (9 Dec 2026).
    assert may_edit("assistant_manager", "leave_records", "*") and not may_edit("assistant_manager", "departments", "*")
    assert not may_edit("system_admin", "employees", "*") and not may_edit("nobody", "leave_records", "reason")


def test_precheck_returns_names_only():
    """It used to pin that any device delete is refused with delete_not_supported_yet. Deletes are accepted now, so this
    pins the rule that replaced it: a delete of an entity the role may not see is refused, and one it may see passes
    precheck (9 Dec 2026)."""
    refused = [dict(origin_counter=3, op="delete", entity="salary_change_notices", field="*", uid="u", new_value=None)]
    assert precheck("assistant_manager", refused) == {"reason": "delete_not_allowed", "origin_counter": 3}
    allowed = [dict(origin_counter=3, op="delete", entity="leave_records", field="*", uid="u", new_value=None)]
    assert precheck("system_admin", allowed) is None


def test_epoch_number():
    assert epoch_number(None) == 0 and epoch_number("1764331200-ab12cd") == 1764331200
    for bad in ("x", "1764331200", "-ab", "12-GG"):
        with pytest.raises(ValueError):
            epoch_number(bad)


def test_wrong_value_type_on_an_existing_record_is_refused(env):
    d, u, rows = leave_session(env, env.adm)
    assert push(env, env.adm, rows).json()["outcome"] == "applied"
    r = push(env, env.adm, [d.row("set", "leave_records", u, "calendar_days", 2, "two")],
             device_last_synced_counter=len(rows))
    assert r.status_code == 422 and r.json()["reason"] == "wrong_value_type"
    assert leave(env, u).calendar_days == 2


@pytest.mark.parametrize("field", ["department_id"])   # Q3 (Mo, 29 Nov 2026): national_id and fingerprint_id sync now
def test_fields_that_do_not_sync_and_raw_references_are_refused_by_name(env, field):
    d = Dev(env.adm)
    row = dict(d.row("set", "employees", env.emp_uid, "position", "clerk", "x"), field=field)
    r = push(env, env.adm, [row])
    assert r.status_code == 422 and r.json()["reason"] == "field_not_synced"
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(Employee.sync_uid == env.emp_uid)).one() is None


# ---- 4b v3: authorship, validation, size cap, concurrency ------------------------------------------------------------

def _main_rows(env, uid):
    with env.factory() as db:
        return db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == "main-hook",
                                                      SyncChangeLog.uid == uid).order_by(SyncChangeLog.origin_counter)).all()


def test_main_stamps_authorship_and_answers_the_device_with_its_own_rows(env):
    d, u, rows = leave_session(env, env.asst)
    forged = d.row("set", "leave_records", u, "created_at", None, datetime(2001, 1, 1, tzinfo=timezone.utc))
    assert push(env, env.asst, rows + [forged]).json()["outcome"] == "applied"
    rec = leave(env, u)
    assert rec.created_by == "sync:" + env.asst and rec.created_at.year != 2001
    mine = _main_rows(env, u)
    assert [(m.field, m.main_seq is not None) for m in mine] == [("created_by", True), ("created_at", True)]
    with env.factory() as db:
        dev_max = db.scalar(select(func.max(SyncChangeLog.main_seq)).where(SyncChangeLog.origin_device_id == env.asst))
    assert min(m.main_seq for m in mine) > dev_max          # numbered after the device's rows, so the answer wins


def test_a_later_created_by_row_on_an_existing_draft_changes_nothing_and_is_answered(env):
    d, u, rows = leave_session(env, env.asst)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    r = push(env, env.asst, [d.row("set", "leave_records", u, "created_by", "asst", "the-owner")])
    assert r.json()["outcome"] == "applied" and leave(env, u).created_by == "sync:" + env.asst
    with env.factory() as db:   # the device's base ("asst") is stale against main's stamp, so it lands as a conflict
        assert db.scalar(select(func.count(SyncConflict.id)).where(SyncConflict.uid == u, SyncConflict.field == "created_by")) == 1


@pytest.mark.parametrize("field,value", [("confirmed_by", "boss"), ("confirmed_at", datetime(2026, 3, 1, tzinfo=timezone.utc)),
                                         ("cancelled_by", "boss"), ("cancelled_at", datetime(2026, 3, 1, tzinfo=timezone.utc)),
                                         ("cancellation_reason", "x")])
@pytest.mark.parametrize("who", ["adm", "asst"])
def test_confirmation_and_cancellation_fields_are_refused_from_any_device(env, field, value, who):
    dev = getattr(env, who)
    d, u, rows = leave_session(env, dev)
    r = push(env, dev, rows + [d.row("set", "leave_records", u, field, None, value)])
    assert r.status_code == 422 and r.json()["reason"] == "leave_authorship_not_allowed"
    assert leave(env, u) is None


@pytest.mark.parametrize("new", ["archived", "terminated", "incomplete"])
def test_employee_status_cannot_be_edited_from_a_device(env, new):
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "status", "active", new)])
    assert r.status_code == 422 and r.json()["reason"] == "employee_status_not_editable_from_device"


def _emp_edit(env, field, new, old=None):
    return push(env, env.adm, [Dev(env.adm).row("set", "employees", env.emp_uid, field, old, new)])


@pytest.mark.parametrize("field,old,new,reason", [
    # Q4: daily_hours and position edits are main-only now, so their screen validation is no
    # longer reachable through a device push (the session is returned with not_editable first).
    ("full_name", "Ann", "   ", "employee_text_invalid"),
    ("full_name", "Ann", " Ann", "employee_text_invalid"),
    # formula openers (reviewer-3, 578a32d): a device cannot write text that an export would turn into a formula
    ("full_name", "Ann", "=HYPERLINK(1)", "employee_text_invalid"),
    ("full_name", "Ann", "+1", "employee_text_invalid"),
    ("full_name", "Ann", "-2", "employee_text_invalid"),
    ("full_name", "Ann", "@SUM(1)", "employee_text_invalid"),
    ("nationality", "egyptian", "martian", "employee_nationality_invalid"),
    ("nationality", "egyptian", "foreign", "employee_passport_required"),
    ("hire_date", date(2024, 1, 1), date(1800, 1, 1), "employee_hire_date_invalid"),
    ("probation_end_date", None, date(2020, 1, 1), "employee_probation_dates_invalid"),
])
def test_employee_edits_get_the_screens_validation(env, field, old, new, reason):
    if field == "probation_end_date":
        with env.factory() as db:
            db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one().probation_start_date = date(2024, 5, 1)
            db.commit()
    r = _emp_edit(env, field, new, old)
    assert r.status_code == 422 and r.json()["reason"] == reason
    with env.factory() as db:
        emp = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        assert emp.full_name == "Ann" and emp.daily_hours == Decimal("8") and emp.nationality != "martian"


def test_employee_edit_leaves_the_same_history_as_the_screen(env):
    from app.models import AuditLog, EmployeeChange
    assert _emp_edit(env, "full_name", "Anna", "Ann").json()["outcome"] == "applied"
    with env.factory() as db:
        emp = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        ch = db.scalars(select(EmployeeChange).where(EmployeeChange.employee_id == emp.id)).all()
        assert [(c.field_name, c.old_value, c.new_value) for c in ch] == [("full_name", "Ann", "Anna")]
        assert "env.adm" not in ch[0].reason and env.adm in ch[0].reason and ch[0].effective_date is not None
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.entity_id == str(emp.id),
                                                               AuditLog.action == "employee_updated")) == 1


def test_department_names_must_be_clean_and_unique(env):
    d = Dev(env.adm)
    other = "other-" + env.tag
    with env.factory() as db:
        db.add(Department(name=other))
        db.commit()
    for name in ("  ", " x"):
        r = push(env, env.adm, [d.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, name)])
        assert r.status_code == 422 and r.json()["reason"] == "department_name_invalid", name
        d = Dev(env.adm)   # nothing applied, so the counter chain starts again
    # a duplicate name collides with the database unique rule: a recorded unique_collision conflict
    # (imported unstamped), not a 409 - and the device's chain continues on the next session
    hit = d.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, other)
    r = push(env, env.adm, [hit])
    assert r.status_code == 200 and r.json()["outcome"] == "applied" and r.json()["conflicts"] == 1, r.text
    with env.factory() as db:
        c = db.scalars(select(SyncConflict).where(SyncConflict.device_id == env.adm)).one()
        assert c.reason == "unique_collision" and c.field == "name" and c.uid == env.dept_uid
        assert db.scalars(select(Department.name).where(
            Department.sync_uid == env.dept_uid)).one() == "dept-" + env.tag
    nxt = d.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, "renamed-" + env.tag)
    r = push(env, env.adm, [nxt])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0, r.text


@pytest.mark.parametrize("change,reason", [
    (dict(charged=3), "leave_charged_days_too_many"),       # 2 calendar days, 3 charged
    (dict(reason=" r"), "leave_dates_or_reason_invalid"),
    (dict(reason=""), "leave_dates_or_reason_invalid"),
])
def test_leave_drafts_get_the_screens_validation(env, change, reason):
    d, u, rows = leave_session(env, env.asst, **change)
    r = push(env, env.asst, rows)
    assert r.status_code == 422 and r.json()["reason"] == reason and leave(env, u) is None


def test_leave_overlap_and_inactive_type_are_refused(env):
    # Dates inside the open month: a record for a closed month is moved into the open one, so an overlap is only an
    # overlap where the two records stay on the dates they were entered with (16 Dec 2026).
    d, u, rows = leave_session(env, env.asst, start=date(2026, 12, 10))
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    d2, u2, rows2 = leave_session(env, env.adm, start=date(2026, 12, 10))
    r = push(env, env.adm, rows2)
    assert r.status_code == 422 and r.json()["reason"] == "leave_overlaps_another" and leave(env, u2) is None
    with env.factory() as db:
        db.scalars(select(LeaveType).where(LeaveType.sync_uid == env.lt_uid)).one().active = False
        db.commit()
        db.query(LeaveRecord).filter(LeaveRecord.sync_uid == u).delete()
        db.commit()
    d3, u3, rows3 = leave_session(env, env.adm)
    r = push(env, env.adm, rows3)
    assert r.status_code == 422 and r.json()["reason"] == "leave_employee_or_type_unavailable"


def test_calendar_days_that_do_not_match_the_dates_are_refused(env):
    d, u, rows = leave_session(env, env.asst)
    rows = [r for r in rows if r["field"] != "calendar_days"]
    d = Dev(env.asst)
    u = str(uuid.uuid4())
    rows = [d.row("create", "leave_records", u)]
    for f, v in (("employee_uid", env.emp_uid), ("leave_type_uid", env.lt_uid), ("start_date", date(2026, 3, 1)),
                 ("end_date", date(2026, 3, 2)), ("calendar_days", 5), ("charged_days", Decimal(1)),
                 ("reason", "r"), ("status", "draft"), ("created_by", "asst")):
        rows.append(d.row("set", "leave_records", u, f, None, v))
    r = push(env, env.asst, rows)
    assert r.status_code == 422 and r.json()["reason"] == "leave_calendar_days_wrong"


def test_leave_creation_writes_the_screens_audit_row(env):
    from app.models import AuditLog
    d, u, rows = leave_session(env, env.asst)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    with env.factory() as db:
        rec = db.scalars(select(LeaveRecord).where(LeaveRecord.sync_uid == u)).one()
        a = db.scalars(select(AuditLog).where(AuditLog.entity_type == "leave_record", AuditLog.entity_id == str(rec.id))).all()
        assert [(x.action, x.actor) for x in a] == [("leave_record_created", "sync:" + env.asst)]


def test_oversize_and_malformed_bodies_are_refused_before_anything_happens(env):
    from app.sync_push_routes import MAX_BODY_BYTES
    hdr = {"X-Sync-Device": env.adm, "Authorization": "Bearer tok-" + env.adm, "content-type": "application/json"}
    with TestClient(app) as c:
        big = c.post("/sync/push", content=b"x" * (MAX_BODY_BYTES + 1), headers=hdr)
        assert big.status_code == 413
        declared = c.post("/sync/push", content=b"{}", headers=dict(hdr, **{"content-length": str(MAX_BODY_BYTES + 1)}))
        assert declared.status_code in (400, 413)       # the client stack may refuse a lying length first
        bad = c.post("/sync/push", content=b"not json", headers=hdr)
        assert bad.status_code == 422 and bad.json()["reason"] == "body_not_acceptable"
        assert c.post("/sync/push", content=b"x" * (MAX_BODY_BYTES + 1)).status_code in (401, 413)
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == 0


@pytest.fixture()
def live():
    """Committed data and real sessions (two requests at once need two connections). Log rows stay: it is append-only."""
    import threading
    from app.db import SessionLocal
    from app.models import EmployeeChange
    tag = uuid.uuid4().hex[:8]
    live = SimpleNamespace(tag=tag, adm1="l1" + tag, adm2="l2" + tag, lock=threading.Lock())
    with SessionLocal() as db:
        for dev in (live.adm1, live.adm2):
            db.add(SyncDeviceState(device_id=dev, role="system_admin", credential_hash=hash_token("tok-" + dev)))
        dept = Department(name="live-" + tag)
        db.add(dept)
        db.flush()
        emp = Employee(code="L" + tag, full_name="Live " + tag, department_id=dept.id, position="clerk",
                       hire_date=date(2024, 1, 1), basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        db.add(emp)
        db.commit()
        live.emp_uid, live.emp_id, live.dept_id = emp.sync_uid, emp.id, dept.id
    a = FastAPI()
    register_sync_push_routes(a, enabled=True, main_device_id="main")
    live.app = a
    yield live
    with SessionLocal() as db:
        db.query(EmployeeChange).filter(EmployeeChange.employee_id == live.emp_id).delete()   # audit rows are immutable and stay
        db.query(SyncConflict).filter(SyncConflict.device_id.in_((live.adm1, live.adm2))).delete()   # committed by these tests
        db.query(Employee).filter(Employee.id == live.emp_id).delete()
        db.query(Department).filter(Department.id == live.dept_id).delete()
        for dev in (live.adm1, live.adm2):
            st = db.get(SyncDeviceState, dev)
            if st is not None:
                db.delete(st)
        db.commit()


def _live_push(live, dev, rows, epoch=None):
    body = dict(protocol_version=1, device_epoch=epoch, device_last_synced_counter=0, rows=rows)
    with TestClient(live.app, raise_server_exceptions=False) as c:
        return c.post("/sync/push", json=body, headers={"X-Sync-Device": dev, "Authorization": "Bearer tok-" + dev})


def _read_epoch():
    from app.db import SessionLocal
    from app.restore_lock import read_restore_epoch
    with SessionLocal() as db:
        return read_restore_epoch(db)


def _slow_context(monkeypatch, seconds):
    import time
    import app.sync_push_routes as pr
    real = pr.build_context

    def slow(*a, **k):
        out = real(*a, **k)
        time.sleep(seconds)         # widens the gap between reading the inputs and applying, where a race would bite
        return out
    monkeypatch.setattr(pr, "build_context", slow)


def test_two_devices_pushing_at_once_are_serialised_so_the_second_sees_the_first(live, monkeypatch):
    import threading
    from app.db import SessionLocal
    _slow_context(monkeypatch, 0.4)
    epoch = _read_epoch()
    out, gate = {}, threading.Barrier(2)

    def go(dev, value):
        row = Dev(dev).row("set", "employees", live.emp_uid, "full_name", "Live " + live.tag, value, epoch=None)
        gate.wait()
        out[dev] = _live_push(live, dev, [row], epoch)

    ts = [threading.Thread(target=go, args=(live.adm1, "A")), threading.Thread(target=go, args=(live.adm2, "B"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert {k: v.status_code for k, v in out.items()} == {live.adm1: 200, live.adm2: 200}, {k: v.text for k, v in out.items()}
    assert sorted(v.json()["conflicts"] for v in out.values()) == [0, 1]          # the second one saw the first one's change
    winner = [k for k, v in out.items() if v.json()["conflicts"] == 0][0]
    with SessionLocal() as db:
        assert db.scalars(select(Employee.full_name).where(Employee.sync_uid == live.emp_uid)).one() == \
            ("A" if winner == live.adm1 else "B")


def test_a_revoke_during_a_push_waits_for_it_and_blocks_the_next_one(live, monkeypatch):
    import threading
    import time
    from datetime import datetime as dt
    from app.db import SessionLocal
    from app.sync_device_auth import revoke_with_credential
    _slow_context(monkeypatch, 0.8)
    epoch = _read_epoch()
    d = Dev(live.adm1)
    first = d.row("set", "employees", live.emp_uid, "full_name", "Live " + live.tag, "first", epoch=None)
    res, times = {}, {}

    def do_push():
        res["push"] = _live_push(live, live.adm1, [first], epoch)
        times["push"] = time.monotonic()

    def do_revoke():
        time.sleep(0.3)               # after the push has locked the device row
        with SessionLocal() as db:
            revoke_with_credential(db, device_id=live.adm1, revoked_by="admin", now=dt.now(timezone.utc))
            db.commit()
        times["revoke"] = time.monotonic()

    ts = [threading.Thread(target=do_push), threading.Thread(target=do_revoke)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert res["push"].status_code == 200 and res["push"].json()["outcome"] == "applied", res["push"].text
    assert times["revoke"] >= times["push"] - 0.05          # the revoke had to wait for the push to commit
    monkeypatch.undo()
    nxt = _live_push(live, live.adm1, [d.row("set", "employees", live.emp_uid, "full_name", "first", "second")], epoch)
    assert nxt.status_code == 401


def test_a_chunked_body_without_a_declared_length_is_capped_too(env):
    from app.sync_push_routes import MAX_BODY_BYTES
    hdr = {"X-Sync-Device": env.adm, "Authorization": "Bearer tok-" + env.adm, "content-type": "application/json"}

    def chunks():
        for _ in range(6):
            yield b"x" * (MAX_BODY_BYTES // 5)
    with TestClient(app) as c:
        assert c.post("/sync/push", content=chunks(), headers=hdr).status_code == 413


def test_employee_in_an_inactive_department_cannot_be_edited_from_a_device(env):
    with env.factory() as db:
        db.scalars(select(Department).where(Department.sync_uid == env.dept_uid)).one().active = False
        db.commit()
    r = _emp_edit(env, "full_name", "Anna", "Ann")
    assert r.status_code == 422 and r.json()["reason"] == "employee_department_unavailable"


def test_a_device_revoked_after_auth_but_before_the_row_lock_is_refused(live):
    """Holds the push advisory lock so the push passes auth and then waits; the revoke lands in that gap."""
    import threading
    import time
    from datetime import datetime as dt
    from sqlalchemy import text
    from app.db import SessionLocal
    from app.sync_device_auth import revoke_with_credential
    epoch = _read_epoch()
    d = Dev(live.adm1)
    row = d.row("set", "employees", live.emp_uid, "full_name", "Live " + live.tag, "gap-" + live.tag, epoch=None)
    res = {}
    blocker = SessionLocal()
    blocker.execute(text("SELECT pg_advisory_xact_lock(hashtext('sync:push'))"))
    t = threading.Thread(target=lambda: res.update(r=_live_push(live, live.adm1, [row], epoch)))
    t.start()
    time.sleep(0.6)                                   # the push is now past auth, waiting on the advisory lock
    assert "r" not in res
    with SessionLocal() as db:
        revoke_with_credential(db, device_id=live.adm1, revoked_by="admin", now=dt.now(timezone.utc))
        db.commit()
    blocker.rollback()
    blocker.close()
    t.join()
    assert res["r"].status_code == 401, res["r"].text
    with SessionLocal() as db:
        assert db.scalars(select(Employee.full_name).where(Employee.sync_uid == live.emp_uid)).one() != "gap-" + live.tag


def test_the_body_cap_is_literally_five_mebibytes(env):
    hdr = {"X-Sync-Device": env.adm, "Authorization": "Bearer tok-" + env.adm, "content-type": "application/json"}
    with TestClient(app) as c:
        assert c.post("/sync/push", content=b"x" * (5 * 1024 * 1024 + 1), headers=hdr).status_code == 413
        assert c.post("/sync/push", content=b"x" * (5 * 1024 * 1024), headers=hdr).status_code != 413
# ---- 4c: employee create from an assistant device ----------------------------------------------------------------------

def emp_session(env, device, code, name="New Hire", extra=None, skip=(), status="incomplete"):
    d, u = Dev(device), str(uuid.uuid4())
    rows = [d.row("create", "employees", u)]
    fields = [("code", code), ("full_name", name), ("department_uid", env.dept_uid), ("nationality", "egyptian"),
              ("hire_date", date(2026, 5, 1)), ("status", status)] + list(extra or [])
    for f, v in fields:
        if f not in skip:
            rows.append(d.row("set", "employees", u, f, None, v))
    return d, u, rows


def employee(env, uid):
    with env.factory() as db:
        return db.scalars(select(Employee).where(Employee.sync_uid == uid)).one_or_none()


def _code_far_from_others():
    """A code nobody else in the test database uses (committed tests may have left some)."""
    from app.db import SessionLocal
    from app.models import EmployeeCodeCounter
    with SessionLocal() as db:
        return db.scalar(select(func.max(EmployeeCodeCounter.last_number))) or 0


def test_assistant_creates_an_incomplete_employee_with_a_free_code(env):
    from app.models import AuditLog, EmployeeServicePeriod, SyncIncompleteEmployee
    base = _code_far_from_others()
    wanted = "MY-%04d" % (base + 5)
    d, u, rows = emp_session(env, env.asst, wanted)
    r = push(env, env.asst, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    e = employee(env, u)
    assert (e.code, e.status, e.full_name, e.position, e.basic_salary, e.daily_hours) == \
        (wanted, "incomplete", "New Hire", "-", Decimal("0"), Decimal("8"))
    assert _main_rows(env, u) == []                          # the code was free: main has nothing to correct
    with env.factory() as db:
        alert = db.scalars(select(SyncIncompleteEmployee).where(SyncIncompleteEmployee.employee_uid == u)).one()
        assert alert.device_id == env.asst and alert.completed_at is None
        assert db.scalar(select(func.count(EmployeeServicePeriod.id)).where(EmployeeServicePeriod.employee_id == e.id)) == 0
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "employee_created_from_device",
                                                               AuditLog.entity_id == str(e.id))) == 1
        from app.employee_codes import allocate_employee_code
        assert int(allocate_employee_code(db)[3:]) > base + 5   # the counter moved past the kept code


def test_taken_code_gets_the_next_number_and_main_answers_with_its_own_row(env):
    base = _code_far_from_others()
    taken = "MY-%04d" % (base + 10)
    with env.factory() as db:
        db.add(Employee(code=taken, full_name="Holder", department_id=db.scalars(select(Department.id).where(
            Department.sync_uid == env.dept_uid)).one(), position="p", hire_date=date(2024, 1, 1),
            basic_salary=Decimal("1"), daily_hours=Decimal("8")))
        db.commit()
    d, u, rows = emp_session(env, env.asst, taken)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    e = employee(env, u)
    assert e.code == "MY-%04d" % (base + 11)
    answer = _main_rows(env, u)
    assert [(m.field, m.main_seq is not None) for m in answer] == [("code", True)]
    with env.factory() as db:
        dev_max = db.scalar(select(func.max(SyncChangeLog.main_seq)).where(SyncChangeLog.origin_device_id == env.asst))
    assert answer[0].main_seq > dev_max
    from app.sync_change_log import value_of
    assert value_of(answer[0].new_value, "employees", u, "code") == e.code
    assert value_of(answer[0].old_value, "employees", u, "code") == taken


def test_a_non_canonical_free_code_is_written_canonically_and_answered(env):
    base = _code_far_from_others()
    d, u, rows = emp_session(env, env.asst, "MY-%05d" % (base + 20))
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    assert employee(env, u).code == "MY-%04d" % (base + 20)
    assert [m.field for m in _main_rows(env, u)] == ["code"]


@pytest.mark.parametrize("code,reason", [("E-1", "employee_code_invalid"), ("my-0001", "employee_code_invalid"),
                                         ("MY-999999", "employee_code_too_far_ahead")])
def test_unusable_codes_are_refused(env, code, reason):
    d, u, rows = emp_session(env, env.asst, code)
    r = push(env, env.asst, rows)
    assert r.status_code == 422 and r.json()["reason"] == reason and employee(env, u) is None


def test_employee_create_needs_the_four_fields(env):
    for skip in ("code", "full_name", "department_uid", "hire_date"):
        d, u, rows = emp_session(env, env.asst, "MY-%04d" % (_code_far_from_others() + 30), skip=(skip,))
        r = push(env, env.asst, rows)
        assert r.status_code == 422 and r.json()["reason"] == "incomplete_record", skip


def test_only_the_assistant_device_may_create_and_only_as_incomplete_with_visible_fields(env):
    code = "MY-%04d" % (_code_far_from_others() + 40)
    d, u, rows = emp_session(env, env.adm, code)                       # admin devices enter employees on main
    assert push(env, env.adm, rows).json()["reason"] == "employee_create_not_supported_yet"
    d, u, rows = emp_session(env, env.fin, code)                       # parity: a finance device writes like HR, but create is assistant-only
    assert push(env, env.fin, rows).json()["reason"] == "employee_create_not_supported_yet"
    assert employee(env, u) is None
    d, u, rows = emp_session(env, env.asst, code, status="active")
    r = push(env, env.asst, rows)
    assert r.status_code == 422 and r.json()["reason"] == "employee_status_not_editable_from_device"
    d, u, rows = emp_session(env, env.asst, code, extra=[("position", "boss")])   # a field it never sees
    assert push(env, env.asst, rows).json()["outcome"] == "returned"
    d, u, rows = emp_session(env, env.asst, code, extra=[("basic_salary", Decimal("9"))])
    r = push(env, env.asst, rows)
    assert r.status_code == 422 and r.json()["reason"] == "salary_needs_effective_date_and_reason"
    assert employee(env, u) is None


def test_assistant_device_edits_the_ordinary_fields_of_an_existing_employee(env):
    """Q5a (Mo, 30 Nov 2026, option 2): name, nationality, national id, fingerprint number, phone and address."""
    d = Dev(env.asst)
    r = push(env, env.asst, [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Anna"),
                             d.row("set", "employees", env.emp_uid, "phone", None, "0100000000"),
                             d.row("set", "employees", env.emp_uid, "address", None, "Test street 1")])
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    with env.factory() as db:
        e = db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid))
        assert (e.full_name, e.phone, e.address) == ("Anna", "0100000000", "Test street 1")
        assert e.basic_salary == Decimal("5000")


@pytest.mark.parametrize("field,value", [("position", "boss"), ("hire_date", date(2020, 1, 1)), ("status", "archived"),
                                         ("code", "ZZ-9"), ("daily_hours", Decimal("6")), ("department_uid", None),
                                         ("basic_salary", Decimal("9000"))])
def test_assistant_device_cannot_edit_the_main_only_fields_of_an_existing_employee(env, field, value):
    d = Dev(env.asst)
    r = push(env, env.asst, [d.row("set", "employees", env.emp_uid, field, None, value if field != "department_uid" else env.dept_uid)])
    assert r.status_code == 422 and r.json()["reason"] in ("employee_edit_not_allowed", "salary_needs_effective_date_and_reason"), r.text
    with env.factory() as db:   # and apply_op itself refuses, without the precheck
        from app.sync_apply_ops import Op
        from app.sync_apply_writer import OpRefused, apply_op
        with pytest.raises(OpRefused) as ex:
            apply_op(db, Op("set", "employees", env.emp_uid, field, None, None, env.asst, 1))
        assert "employee_edit_not_allowed" in str(ex.value.args) or "salary" in str(ex.value.args)


def test_an_incomplete_employee_is_not_counted_as_former_or_active(env):
    from app.models import SyncIncompleteEmployee
    base = _code_far_from_others()
    d, u, rows = emp_session(env, env.asst, "MY-%04d" % (base + 50))
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    with env.factory() as db:
        assert db.scalar(select(func.count(Employee.id)).where(Employee.status.notin_(["active", "incomplete"]),
                                                               Employee.sync_uid == u)) == 0
        assert db.scalar(select(func.count(Employee.id)).where(Employee.status == "active", Employee.sync_uid == u)) == 0


def test_completing_an_incomplete_employee(env):
    from app.models import AuditLog, EmployeeServicePeriod, SyncIncompleteEmployee
    from app.sync_incomplete import IncompleteEmployeeError, complete_incomplete_employee, open_incomplete_count
    d, u, rows = emp_session(env, env.asst, "MY-%04d" % (_code_far_from_others() + 60))
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    ok = dict(employee_uid=u, position="Waiter", basic_salary=Decimal("5000"), daily_hours=Decimal("8"), completed_by="admin")
    with env.factory() as db:
        before = open_incomplete_count(db)
        assert before >= 1
        for bad in ({"position": " "}, {"basic_salary": Decimal("0")}, {"basic_salary": 5000}, {"daily_hours": Decimal("25")},
                    {"completed_by": ""}, {"employee_uid": str(uuid.uuid4())}):
            with pytest.raises(IncompleteEmployeeError):
                complete_incomplete_employee(db, **{**ok, **bad})
        e = complete_incomplete_employee(db, **ok)
        assert (e.status, e.position, e.basic_salary) == ("active", "Waiter", Decimal("5000"))
        assert open_incomplete_count(db) == before - 1
        sp = db.scalars(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == e.id)).all()
        assert [(p.start_date, p.end_date) for p in sp] == [(date(2026, 5, 1), None)]
        assert db.scalar(select(func.count(AuditLog.id)).where(
            AuditLog.action == "employee_completed_after_device_creation", AuditLog.entity_id == str(e.id))) == 1
        with pytest.raises(IncompleteEmployeeError):          # second call refused
            complete_incomplete_employee(db, **ok)
        db.rollback()


def test_migration_0089_table_and_unique_uid():
    from sqlalchemy import inspect
    from app.db import engine
    insp = inspect(engine)
    assert "sync_incomplete_employees" in insp.get_table_names()
    assert any(c["column_names"] == ["employee_uid"] for c in insp.get_unique_constraints("sync_incomplete_employees"))


def test_no_screen_path_turns_incomplete_into_active_by_hand():
    import inspect as _i
    from app import main
    assert 'status = "active"' not in _i.getsource(main.edit_employee)   # the edit screen never touches status
    src = _i.getsource(main.rehire_employee) if hasattr(main, "rehire_employee") else ""
    assert src == "" or 'status != "archived"' in src                    # rehire needs an archived employee


def test_completion_refused_when_the_employee_is_no_longer_incomplete(env):
    from app.sync_incomplete import IncompleteEmployeeError, complete_incomplete_employee
    d, u, rows = emp_session(env, env.asst, "MY-%04d" % (_code_far_from_others() + 70))
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    with env.factory() as db:
        db.scalars(select(Employee).where(Employee.sync_uid == u)).one().status = "archived"
        db.flush()
        with pytest.raises(IncompleteEmployeeError):
            complete_incomplete_employee(db, employee_uid=u, position="x", basic_salary=Decimal("1"),
                                         daily_hours=Decimal("8"), completed_by="admin")
        db.rollback()


def test_dashboard_former_employee_counts_exclude_incomplete():
    import pathlib
    src = pathlib.Path("app/main.py").read_text(encoding="utf-8")
    assert src.count('Employee.status.notin_(["active", "incomplete"])') == 2
    assert 'func.count(Employee.id)).where(Employee.status != "active")' not in src


def test_position_department_and_hours_edits_are_main_only_q4(env):
    """Q4 (Mo, 29 Nov 2026): position, department and daily-hours edits are
    blocked on devices like salary - the session is returned with not_editable, nothing is
    written, and other employee fields still sync from an administrator device."""
    devs = ["q4adm%d-%s" % (i, env.tag) for i in range(4)]
    with env.factory() as db:
        for dev in devs:
            db.add(SyncDeviceState(device_id=dev, role="system_admin",
                                   credential_hash=hash_token("tok-" + dev)))
        db.commit()
    random_dept_uid = str(uuid.uuid4())
    attempts = [("position", "clerk", "boss"),
                ("department_uid", env.dept_uid, random_dept_uid),
                ("daily_hours", Decimal("8.00"), Decimal("9.00"))]
    for dev, (field, old, new) in zip(devs, attempts):
        r = push(env, dev, [Dev(dev).row("set", "employees", env.emp_uid, field, old, new)])
        assert r.status_code == 200 and r.json()["outcome"] == "returned", (field, r.text)
        assert r.json()["reason"] == "not_editable", field
        # names only, never a value - the random department uid must not be echoed either
        assert "boss" not in r.text and "9.00" not in r.text and random_dept_uid not in r.text
    with env.factory() as db:
        emp = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        assert emp.position == "clerk" and emp.daily_hours == Decimal("8.00")
        assert emp.department_id == db.scalars(select(Department.id).where(
            Department.sync_uid == env.dept_uid)).one()
        assert db.query(SyncChangeLog).filter(
            SyncChangeLog.origin_device_id.in_(devs)).count() == 0
    ok = push(env, devs[3], [Dev(devs[3]).row("set", "employees", env.emp_uid,
                                              "full_name", "Ann", "Anna")])
    assert ok.json()["outcome"] == "applied"


def test_q4_returned_session_for_a_main_only_field_carries_the_message(env):
    """Q4 wiring: a session returned for a main-only field (position here) carries the operator
    message in the response; a not_editable return for any OTHER field (a finance device editing
    a normal field) does not, because the message names the main-only rule specifically."""
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "position", "clerk", "boss")])
    assert r.json()["outcome"] == "returned" and r.json()["reason"] == "not_editable", r.text
    assert r.json()["message"] == "الوظيفة والقسم وساعات العمل اليومية تعدل من الجهاز الرئيسي فقط"
    # Finance writes like HR (Mo, 3 Dec 2026 22:58:13): the same main-only field is returned with the same message.
    # No other field is returned as not_editable for admin or finance any more, so the message-less branch has no
    # reachable case here; an ordinary field such as full_name is applied.
    f = Dev(env.fin)
    r2 = push(env, env.fin, [f.row("set", "employees", env.emp_uid, "position", "clerk", "boss")])
    assert r2.json()["outcome"] == "returned" and r2.json()["reason"] == "not_editable", r2.text
    assert r2.json()["message"] == "الوظيفة والقسم وساعات العمل اليومية تعدل من الجهاز الرئيسي فقط"


def test_employee_hours_or_salary_invalid_end_to_end(env):
    """Q4 gap: employee_hours_or_salary_invalid had no end-to-end test. Instinct holds an employee
    whose daily_hours is outside (0, 24] (legacy or hand-edited data); a device session TOUCHING
    that employee is refused with that reason and applies nothing, and the device chains on the
    last accepted row for its next session about another record."""
    with env.factory() as db:
        emp = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        emp.daily_hours = Decimal("25")
        db.commit()
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Zed")])
    assert r.status_code == 422 and r.json()["reason"] == "employee_hours_or_salary_invalid", r.text
    with env.factory() as db:
        assert db.scalars(select(Employee.full_name).where(
            Employee.sync_uid == env.emp_uid)).one() == "Ann"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == 0
    # the device discards the refused row and chains on the last accepted row: a session about a
    # healthy record still applies
    d2 = Dev(env.adm)
    ok = push(env, env.adm, [d2.row("set", "departments", env.dept_uid, "name",
                                    "dept-" + env.tag, "renamed-" + env.tag)])
    assert ok.json()["outcome"] == "applied", ok.text


def test_push_after_re_pairing_through_the_approve_flow_continues_the_chain_and_pull_works(env):
    """A device is revoked and re-paired (code, then the administrator's approval). Instinct keeps its old log rows 1..N, so the
    counters must NOT be reset: the device continues at N+1 (a reset wedges it). The old token is dead; the device's own
    new token works for push and pull only after approval."""
    import hashlib
    from app.db import engine
    from app.models import AuditLog
    from app.sync_device_auth import revoke_with_credential
    from app.sync_pairing_routes import register_sync_pairing_routes
    from app.sync_pairing_store import approve_repair, issue_slot
    from app.sync_pull_routes import register_sync_pull_routes
    own = "dev-own-" + env.tag
    d = Dev(env.adm)
    assert push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Anna")]).json()["outcome"] == "applied"
    with env.factory() as db:
        revoke_with_credential(db, device_id=env.adm, revoked_by="system_admin", now=T0)
        db.commit()
    row2 = d.row("set", "employees", env.emp_uid, "full_name", "Anna", "Anne")   # counter 2, built once
    assert push(env, env.adm, [row2], device_last_synced_counter=1).status_code == 401   # revoked: old token is dead
    slot = "rp-" + env.tag
    with env.factory() as db:
        code = issue_slot(db, slot=slot, intended_role="system_admin", now=datetime.now(timezone.utc), lifetime_minutes=10)
        db.commit()
    before = len(app.router.routes)
    register_sync_pairing_routes(app, enabled=True, main_device_id="main-hook")
    register_sync_pull_routes(app, enabled=True, main_device_id="main-hook")
    try:
        with TestClient(app) as c:
            r = c.post("/sync/pairing/redeem", json={"slot": slot, "device_id": env.adm, "code": code,
                                                     "last_counter": 1,   # what the real client sends from its state file
                                                     "token_hash": hashlib.sha256(own.encode()).hexdigest()})
            assert r.status_code == 202 and "token" not in r.text
            hdr = {"X-Sync-Device": env.adm, "Authorization": "Bearer " + own}
            body = dict(protocol_version=1, device_epoch=None, device_last_synced_counter=1, rows=[row2])
            assert c.post("/sync/push", json=body, headers=hdr).status_code == 401      # waiting: no credential yet
            assert c.post("/sync/pairing/status", json={"slot": slot, "device_id": env.adm, "token": own}).status_code == 202
            with env.factory() as db:
                approve_repair(db, slot=slot, now=datetime.now(timezone.utc))
                db.commit()
            assert c.post("/sync/pairing/status", json={"slot": slot, "device_id": env.adm, "token": own}).status_code == 200
            ans = c.post("/sync/push", json=body, headers=hdr)
            with env.factory() as db:
                base = db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0
            pulled = c.get(f"/sync/pull?since={base}", headers=hdr)
    finally:
        del app.router.routes[before:]
    assert ans.status_code == 200 and ans.json()["outcome"] == "applied", ans.text   # N+1 continues, no gap
    assert pulled.status_code == 200
    with env.factory() as db:
        assert db.scalars(select(Employee.full_name).where(Employee.sync_uid == env.emp_uid)).one() == "Anne"
        st = db.get(SyncDeviceState, env.adm)
        assert (st.status, st.last_counter_received, st.revoked_by, st.revoked_at) == ("active", 2, None, None)


def test_a_conflicted_field_converges_on_pull_and_the_conflict_stays_recorded(env):
    """9 Dec 2026: a device whose edit lost kept showing its own value forever, because a conflicted row is consumed
    without a main_seq stamp. Instinct now answers with its own value, so the next pull brings it, and the conflict row stays
    pending for the decision screen - the payroll report and the laptop must not disagree."""
    from app.sync_pull_routes import register_sync_pull_routes
    before = len(app.router.routes)
    register_sync_pull_routes(app, enabled=True, main_device_id="main-hook")
    try:
        d, u, rows = leave_session(env, env.adm, days=2)
        assert push(env, env.adm, rows).json()["outcome"] == "applied"
        with env.factory() as db:
            base = db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0
        loser = Dev(env.fin)   # edits from a base main no longer holds: its value loses
        r = push(env, env.fin, [loser.row("set", "leave_records", u, "charged_days", Decimal(5), Decimal(3))])
        assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 1, r.text
        with env.factory() as db:
            c = db.scalars(select(SyncConflict).where(SyncConflict.device_id == env.fin)).one()
            assert (c.field, c.reason, c.status) == ("charged_days", "same_field_changed", "pending")
        assert leave(env, u).charged_days == Decimal(2)          # main kept its value
        with TestClient(app) as client:
            got = client.get(f"/sync/pull?since={base}",
                             headers={"X-Sync-Device": env.fin, "Authorization": "Bearer tok-" + env.fin}).json()
    finally:
        del app.router.routes[before:]
    answers = [row for row in got["rows"] if row["uid"] == u and row["field"] == "charged_days"]
    assert answers, got["rows"]
    from app.sync_change_log import value_of
    assert value_of(answers[-1]["value"], "leave_records", u, "charged_days") == Decimal(2)   # what main holds


def test_a_refused_push_is_recorded_so_the_device_is_not_stuck(env):
    """A push refused for a rule the session broke answered 422 with no record: the device retried the same refusal for
    ever, its counter stayed at zero, and /sync/refused showed nothing (review, 16 Dec 2026). Both exception branches
    are driven here."""
    from app.models import SyncRefusedPush

    # 1. A session the record guard refuses: an employee create that leaves a required field out.
    d, uid = Dev(env.asst), str(uuid.uuid4())
    rows = [d.row("create", "employees", uid), d.row("set", "employees", uid, "code", None, "E" + env.tag)]
    r = push(env, env.asst, rows)
    assert r.status_code == 422, r.text
    assert r.json()["reason"] == "incomplete_record", r.json()
    assert count(env, SyncRefusedPush, SyncRefusedPush.device_id == env.asst) == 1, "the refusal is not recorded"

    # 2. A session the chain check refuses: a tampered row hash.
    d2, uid2 = Dev(env.asst), str(uuid.uuid4())
    rows2 = [d2.row("create", "leave_records", uid2, tamper=True)]
    r2 = push(env, env.asst, rows2)
    assert r2.status_code == 422, r2.text
    assert r2.json()["reason"] == "session_not_acceptable", r2.json()
    reasons = set()
    with env.factory() as db:
        reasons = {row.reason for row in db.scalars(select(SyncRefusedPush)).all()}
    assert "session_not_acceptable" in reasons, reasons
    assert "incomplete_record" in reasons, reasons


def test_a_leave_record_from_a_device_is_placed_like_the_screen(env):
    """A record pushed from a device for a month past its cutoff was stored in that closed month, untagged, so no run
    ever counted it. It now goes through the same place_month as the screen: the dates move to the same day of the open
    month and retroactive_for_month carries the month it was about (review, 16 Dec 2026)."""
    from app.leave_workflow import create_leave_draft

    start = date(2026, 9, 10)
    with env.factory() as db:
        employee = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        leave_type = db.scalars(select(LeaveType).where(LeaveType.sync_uid == env.lt_uid)).one()
        screen = create_leave_draft(db, employee_id=employee.id, leave_type_id=leave_type.id,
                                    start_date=start, end_date=start + timedelta(days=1),
                                    charged_days=Decimal(2), reason="screen", actor="hr")
        from_screen = (screen.start_date, screen.end_date, screen.retroactive_for_month)
        db.rollback()
    d, u, rows = leave_session(env, env.asst, start=start)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    record = leave(env, u)
    assert (record.start_date, record.end_date, record.retroactive_for_month) == from_screen
    assert record.retroactive_for_month == date(2026, 9, 1), record.retroactive_for_month
    assert record.start_date == date(2026, 12, 10), record.start_date


def test_an_approved_run_moves_a_device_leave_instead_of_refusing_it(env):
    """An approved or closed payroll run makes the month not open, and the entry moves to the next open month carrying
    the month it was about. The screen never refuses it, so the device's push must not either (16 Dec 2026)."""
    from app.models import PayrollRun

    with env.factory() as db:
        db.add(PayrollRun(period_start=date(2026, 12, 1), period_end=date(2026, 12, 31),
                          pay_date=date(2027, 1, 5), status="approved", created_by="hr"))
        db.commit()
    d, u, rows = leave_session(env, env.asst, start=date(2026, 12, 10))
    r = push(env, env.asst, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    record = leave(env, u)
    assert record.retroactive_for_month == date(2026, 12, 1), record.retroactive_for_month
    assert record.start_date == date(2027, 1, 10), record.start_date


def _notes(env, uid):
    from app.models import AuditLog
    with env.factory() as db:
        record = db.scalars(select(LeaveRecord).where(LeaveRecord.sync_uid == uid)).one_or_none()
        if record is None:
            return None
        return sorted(db.scalars(select(AuditLog.action).where(
            AuditLog.entity_type == "leave_record", AuditLog.entity_id == str(record.id),
            AuditLog.action.in_(("leave_retroactive_dates_conflict", "leave_retroactive_cross_month_review")))).all())


def test_a_leave_record_in_the_open_month_is_applied_with_no_review_note(env):
    """The placement step returns its notes with the values now; the path where nothing moves must still hand back a
    pair. It returned the values alone and every open-month leave push was refused with
    "too many values to unpack (expected 2)" - invisible while another test had left a closed month behind it, which is
    how it read as a flaky test (16 Dec 2026)."""
    d, u, rows = leave_session(env, env.asst, start=date(2026, 12, 10))
    response = push(env, env.asst, rows)
    assert response.status_code == 200 and response.json()["outcome"] == "applied", response.text
    assert _notes(env, u) == [], "a record that did not move carries no review note"


def test_a_review_note_stays_with_the_record_it_belongs_to(env):
    """Two records in one session: the one that collides carries the conflict note and the other carries nothing. The
    notes used to live in db.info, session state that outlived the record that wrote it (review, 16 Dec 2026)."""
    session = Dev(env.asst)   # one chain for every push of this device, as a real device has
    _d, u, rows = leave_session(env, env.asst, start=date(2026, 12, 10), dev=session)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    _d2, colliding, rows_colliding = leave_session(env, env.asst, start=date(2026, 9, 10), dev=session)
    _d3, clean, rows_clean = leave_session(env, env.asst, start=date(2026, 9, 20), dev=session)
    response = push(env, env.asst, rows_colliding + rows_clean)
    assert response.status_code == 200 and response.json()["outcome"] == "applied", response.text
    assert _notes(env, colliding) == ["leave_retroactive_dates_conflict"]
    assert _notes(env, clean) == [], "a note belongs to the record that earned it"
