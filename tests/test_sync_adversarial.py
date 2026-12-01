"""Adversarial sync tests: the gaps the 28 Nov review plan found (A1, D2, B4, C5, B5, D7).

Covers what the stage suites and the multi-instance harness do not: two devices
pushing at the same instant, an explicit revoked-device push, conflict content
never reaching any device, the 1000-row push cap, a conflict storm on one field,
and revoking a device while its returned session is still pending.

Runs on PostgreSQL only. The single-connection tests roll back like the stage 4
suites; the race test needs two REAL connections (one per thread), so it commits
its fixtures and removes them again in teardown, except the append-only log
rows, which are tag-unique per run — run it against a scratch database like the
other race tests.
"""
import json
import threading
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker

from app import sync_journal_hook as hook
from app.db import engine, get_db, SessionLocal
from app.main import app
from app.models import (Department, Employee, SyncChangeLog, SyncConflict, SyncDeviceState,
                        SyncReturnedSession)
from app.snapshot_codec import decode_snapshot
from app.sync_change_log import GENESIS_HASH, _encode, canonical_time, row_hash, value_of
from app.sync_conflict_decisions import apply_decision
from app.sync_device_auth import hash_token, revoke_with_credential
from app.sync_pull_routes import register_sync_pull_routes
from app.sync_push_routes import MAX_ROWS, register_sync_push_routes

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="postgresql only")

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


class Dev:
    """Builds a valid hash chain for one device, like the device's own change log would."""

    def __init__(self, device):
        self.device, self.counter, self.prev = device, 0, GENESIS_HASH

    def row(self, op, entity, uid, field="*", old=None, new=None, epoch=None):
        self.counter += 1
        o = _encode(entity, uid, field, old) if op == "set" else None
        n = _encode(entity, uid, field, new) if op == "set" else None
        when = canonical_time(T0)
        h = row_hash(self.prev, self.device, self.counter, op, entity, uid, field, o, n, when, epoch)
        r = dict(origin_device_id=self.device, origin_counter=self.counter, prev_hash=self.prev,
                 row_hash=h, op=op, entity=entity, uid=uid, field=field,
                 old_value=o, new_value=n, local_time=when, restore_epoch=epoch)
        self.prev = h
        return r


@pytest.fixture()
def env():
    """One outer transaction, rolled back; push and pull routes both registered."""
    conn = engine.connect()
    outer = conn.begin()
    factory = sessionmaker(bind=conn, autoflush=False, autocommit=False,
                           join_transaction_mode="create_savepoint")
    hook.install(factory, "adv-hook")
    tag = uuid.uuid4().hex[:6]
    env = SimpleNamespace(factory=factory, tag=tag, main_id="main-" + tag,
                          asst="asst-" + tag, fin="fin-" + tag, adm="adm-" + tag)
    with factory() as db:
        for dev, role in ((env.asst, "assistant_manager"), (env.fin, "finance"),
                          (env.adm, "system_admin")):
            db.add(SyncDeviceState(device_id=dev, role=role,
                                   credential_hash=hash_token("tok-" + dev)))
        dept = Department(name="dept-" + tag, active=True)
        db.add(dept)
        db.flush()
        emp = Employee(code="E" + tag, full_name="Ann", department_id=dept.id, position="clerk",
                       hire_date=date(2024, 1, 1), basic_salary=Decimal("5000"),
                       daily_hours=Decimal("8"))
        db.add(emp)
        db.flush()
        env.emp_uid, env.dept_uid = emp.sync_uid, dept.sync_uid
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    before = len(app.router.routes)
    register_sync_push_routes(app, enabled=True, main_device_id=env.main_id)
    register_sync_pull_routes(app, enabled=True, main_device_id=env.main_id)
    try:
        yield env
    finally:
        del app.router.routes[before:]
        app.dependency_overrides.clear()
        hook.uninstall(factory)
        outer.rollback()
        conn.close()


def push(env, device, rows, **over):
    body = dict(protocol_version=1, device_epoch=None, device_last_synced_counter=0, rows=rows)
    body.update(over)
    with TestClient(app) as c:
        return c.post("/sync/push", json=body, headers={"X-Sync-Device": device,
                                                        "Authorization": "Bearer tok-" + device})


class _PulledResponse:
    """A merged multi-page pull shaped like the httpx Response the tests already use."""

    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


def pull(env, device, since=0):
    """Pull every page from `since` and merge the rows, the way a real device loops until
    has_more is false. A shared scratch database accumulates stamped rows from the committed
    race fixtures, so a single first page (default 500) would cut this test's own rows off
    the end once the leftovers outgrow one page."""
    rows, cursor = [], since
    with TestClient(app) as c:
        for _ in range(100):
            r = c.get("/sync/pull", params={"since": cursor},
                      headers={"X-Sync-Device": device, "Authorization": "Bearer tok-" + device})
            body = r.json()
            if r.status_code != 200 or "rows" not in body:
                return r                       # error checks (401/409) use the raw response
            rows.extend(body["rows"])
            if not body["has_more"]:
                body["rows"] = rows
                return _PulledResponse(r.status_code, body)
            assert body["last_main_seq"] > cursor, (
                "pull made no progress while has_more is true: last_main_seq=%r since=%r"
                % (body["last_main_seq"], cursor))
            cursor = body["last_main_seq"]
    raise AssertionError("pull did not finish after 100 pages: has_more stayed true")


def count(env, model, *where):
    with env.factory() as db:
        return db.scalar(select(func.count()).select_from(model).where(*where))


def position(env):
    with env.factory() as db:
        return db.scalars(select(Employee.position).where(Employee.sync_uid == env.emp_uid)).one()


def full_name(env):
    with env.factory() as db:
        return db.scalars(select(Employee.full_name).where(Employee.sync_uid == env.emp_uid)).one()


def test_two_devices_pushing_at_the_same_time_serialize():
    """A1: two devices race one field. The advisory lock serializes them; the loser
    gets a conflict, never a silent overwrite, and nothing applies twice."""
    tag = uuid.uuid4().hex[:8]
    d1, d2, main_id = "race-a-" + tag, "race-b-" + tag, "race-main-" + tag
    with SessionLocal() as db:
        dept = Department(name="race-" + tag, active=True)
        db.add(dept)
        for dev in (d1, d2):
            db.add(SyncDeviceState(device_id=dev, role="system_admin",
                                   credential_hash=hash_token("tok-" + dev)))
        db.commit()
        uid, base = dept.sync_uid, dept.name

    race_app = FastAPI()

    def override_get_db():
        with SessionLocal() as db:
            yield db

    race_app.dependency_overrides[get_db] = override_get_db
    register_sync_push_routes(race_app, enabled=True, main_device_id=main_id)
    barrier, results, errors = threading.Barrier(2), {}, []

    def go(dev, new_name):
        rows = [Dev(dev).row("set", "departments", uid, "name", base, new_name)]
        body = dict(protocol_version=1, device_epoch=None, device_last_synced_counter=0,
                    rows=rows)
        try:
            with TestClient(race_app) as client:
                barrier.wait(timeout=20)
                results[dev] = client.post(
                    "/sync/push", json=body,
                    headers={"X-Sync-Device": dev, "Authorization": "Bearer tok-" + dev})
        except Exception as exc:  # barrier broken, connection error: fail loudly below
            errors.append(repr(exc))

    name_a, name_b = "race-a-name-" + tag, "race-b-name-" + tag
    threads = [threading.Thread(target=go, args=(d1, name_a)),
               threading.Thread(target=go, args=(d2, name_b))]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not errors and not any(t.is_alive() for t in threads)
        assert set(results) == {d1, d2}
        for response in results.values():
            assert response.status_code == 200 and response.json()["outcome"] == "applied"
        # Exactly one session won the field; the other was told it conflicts.
        assert sorted(r.json()["conflicts"] for r in results.values()) == [0, 1]
        with SessionLocal() as db:
            final = db.scalars(select(Department.name).where(Department.sync_uid == uid)).one()
            assert final in (name_a, name_b)
            loser = d2 if final == name_a else d1
            conflicts = db.scalars(select(SyncConflict).where(
                SyncConflict.device_id.in_([d1, d2]))).all()
            assert len(conflicts) == 1 and conflicts[0].device_id == loser
            assert conflicts[0].reason == "same_field_changed"
            for dev in (d1, d2):   # each device's session imported exactly once
                assert db.scalar(select(func.count()).select_from(SyncChangeLog).where(
                    SyncChangeLog.origin_device_id == dev)) == 1
    finally:
        with SessionLocal() as db:
            # sync_change_log is append-only (trigger-enforced): its tagged rows
            # stay, like the committed fixtures of the other race tests.
            db.execute(delete(SyncConflict).where(SyncConflict.device_id.in_([d1, d2])))
            db.execute(delete(SyncDeviceState).where(SyncDeviceState.device_id.in_([d1, d2])))
            db.execute(delete(Department).where(Department.sync_uid == uid))
            db.commit()


def test_revoked_device_push_is_refused_and_writes_nothing(env):
    """D2: a device that pushed fine before gets the uniform 401 after revocation,
    and its push applies and imports nothing."""
    d = Dev(env.adm)
    ok = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name",
                                   "Ann", "Anna")])
    assert ok.status_code == 200 and ok.json()["outcome"] == "applied"
    assert full_name(env) == "Anna"
    imported = count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm)
    assert imported == 1
    with env.factory() as db:
        revoke_with_credential(db, device_id=env.adm, revoked_by="admin", now=T0)
        db.commit()
    refused = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name",
                                        "Anna", "Anna B")])
    assert refused.status_code == 401
    assert full_name(env) == "Anna"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == imported
    assert count(env, SyncConflict, SyncConflict.device_id == env.adm) == 0


def test_conflict_content_never_reaches_a_device(env):
    """B4: a pending conflict holds both values for the administrator; no device
    ever receives the conflicting value, whatever its role."""
    # Seeded directly: Q4 (Mo, 29 Nov 2026) blocks device edits of position, so the push
    # that used to create this conflict would now be returned with not_editable.
    with env.factory() as db:
        db.add(SyncConflict(device_id=env.adm, origin_counter=1, entity="employees",
                            uid=env.emp_uid, field="position", reason="same_field_changed",
                            device_old_value="manager", device_new_value="senior",
                            main_value="clerk", received_at=T0))
        db.commit()
    assert count(env, SyncConflict, SyncConflict.device_id == env.adm) == 1
    # A legitimate main-origin change on the same field keeps the test honest:
    # finance MUST see it, the assistant MUST NOT, and nobody may see "senior".
    from app.sync_change_log import record_change, stamp_main_seq
    with env.factory() as db:
        row = record_change(db, device_id=env.main_id, entity="employees", uid=env.emp_uid,
                            field="position", old="clerk", new="head clerk", local_time=T0)
        visible = record_change(db, device_id=env.main_id, entity="employees", uid=env.emp_uid,
                                field="full_name", old="Ann", new="Anna", local_time=T0)
        stamp_main_seq(db, [row, visible])
        db.commit()
    finance = pull(env, env.fin)
    assert finance.status_code == 200 and "head clerk" in finance.text
    assert "senior" not in finance.text
    assistant = pull(env, env.asst)
    assert assistant.status_code == 200 and "Anna" in assistant.text
    assert "head clerk" not in assistant.text and "senior" not in assistant.text
    assert "position" not in assistant.text


def test_push_row_cap(env):
    """C5: a session of exactly 1000 rows applies; 1001 is refused whole and
    imports nothing. The literal pins the current writer default (MAX_ROWS in
    app/sync_push_routes.py): a mutation that moves the constant must fail here."""
    d = Dev(env.adm)
    name = "dept-" + env.tag
    assert MAX_ROWS == 1000   # the pinned writer default this test proves
    rows = [d.row("set", "departments", env.dept_uid, "name", name, name)
            for _ in range(1000)]
    r = push(env, env.adm, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    assert r.json()["last_counter"] == 1000
    over = [d.row("set", "departments", env.dept_uid, "name", name, name)
            for _ in range(1001)]
    r2 = push(env, env.adm, over)
    assert r2.status_code == 422 and r2.json()["reason"] == "body_not_acceptable"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == MAX_ROWS


def test_conflict_storm_same_field_stays_decidable(env):
    """B5: two stale edits of one field from one device both wait as distinct
    conflicts; the row never moves until the administrator decides each one."""
    d = Dev(env.adm)
    r1 = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name",
                                   "Stranger One", "Name One")])
    r2 = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name",
                                   "Stranger Two", "Name Two")])
    assert r1.json()["conflicts"] == 1 and r2.json()["conflicts"] == 1
    assert full_name(env) == "Ann"
    with env.factory() as db:
        conflicts = db.scalars(select(SyncConflict).where(
            SyncConflict.device_id == env.adm).order_by(SyncConflict.id)).all()
        assert len(conflicts) == 2 and all(c.status == "pending" for c in conflicts)
        first_id, second_id = conflicts[0].id, conflicts[1].id

        def apply_op(db, op, as_decided=False):
            assert as_decided
            value = value_of(op.new_value, op.entity, op.uid, op.field)
            db.execute(Employee.__table__.update().where(
                Employee.sync_uid == op.uid).values(full_name=value))

        first = apply_decision(db, first_id, decision="accept",
                               decided_by="admin", apply_op=apply_op, now=T0)
        db.commit()
        assert first.status == "accepted"
    assert full_name(env) == "Name One"
    with env.factory() as db:
        second = apply_decision(db, second_id, decision="reject",
                                decided_by="admin", apply_op=apply_op, now=T0)
        db.commit()
        assert second.status == "rejected"
    assert full_name(env) == "Name One"
    assert count(env, SyncConflict, SyncConflict.device_id == env.adm,
                 SyncConflict.status == "pending") == 0


def test_revoke_while_returned_session_pending(env):
    """D7: revocation works while a returned session blocks the device; after
    revocation the answer is the uniform 401 (auth runs before the block), the
    returned record is kept, and nothing is applied."""
    d = Dev(env.fin)  # finance is read-only: the session is returned, then blocks
    rows = [d.row("set", "employees", env.emp_uid, "position", "clerk", "boss")]
    r = push(env, env.fin, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "returned"
    blocked = push(env, env.fin, rows)  # re-sent whole: still blocked
    assert blocked.status_code == 409 and blocked.json()["reason"] == "returned_pending"
    with env.factory() as db:
        revoke_with_credential(db, device_id=env.fin, revoked_by="admin", now=T0)
        db.commit()
    after = push(env, env.fin, rows)
    assert after.status_code == 401
    assert position(env) == "clerk"
    assert count(env, SyncReturnedSession, SyncReturnedSession.device_id == env.fin) == 1
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.fin) == 0


def test_duplicate_code_and_field_conflict_resolve_in_one_round(env):
    """A3: one round, two collisions. The assistant's second create reuses the
    code its first create just took (as two offline devices would): rule 7 gives
    it the next code and the return path carries the correction. An admin edit
    with a stale base in the same round becomes a conflict (rule 3)."""
    from app.models import EmployeeCodeCounter
    with env.factory() as db:
        top = db.scalar(select(EmployeeCodeCounter.last_number).where(EmployeeCodeCounter.id == 1)) or 0
    wanted, corrected = "MY-%04d" % (top + 1), "MY-%04d" % (top + 2)

    def create_rows(d, uid, code, name):
        rows = [d.row("create", "employees", uid)]
        for f, v in [("code", code), ("full_name", name), ("department_uid", env.dept_uid),
                     ("nationality", "egyptian"), ("hire_date", date(2026, 5, 1)), ("status", "incomplete")]:
            rows.append(d.row("set", "employees", uid, f, None, v))
        return rows

    asst, u1, u2 = Dev(env.asst), str(uuid.uuid4()), str(uuid.uuid4())
    r1 = push(env, env.asst, create_rows(asst, u1, wanted, "First Hire"))
    assert r1.status_code == 200 and r1.json()["outcome"] == "applied", r1.text

    adm = Dev(env.adm)   # stale base: says "manager", the row holds "clerk"
    r2 = push(env, env.adm, [adm.row("set", "employees", env.emp_uid, "full_name", "Stranger", "Boss")])
    assert r2.json()["outcome"] == "applied" and r2.json()["conflicts"] == 1
    assert full_name(env) == "Ann"   # rule 3: the row waits for the administrator

    r3 = push(env, env.asst, create_rows(asst, u2, wanted, "Second Hire"))
    assert r3.status_code == 200 and r3.json()["outcome"] == "applied", r3.text
    with env.factory() as db:
        codes = {e.sync_uid: (e.code, e.status) for e in db.scalars(
            select(Employee).where(Employee.sync_uid.in_([u1, u2])))}
    assert codes[u1] == (wanted, "incomplete")        # first come keeps the code
    assert codes[u2] == (corrected, "incomplete")     # rule 7: the duplicate is corrected, not refused
    pulled = pull(env, env.asst, since=0).json()
    correction = [r for r in pulled["rows"] if r.get("uid") == u2 and r.get("field") == "code"]
    assert len(correction) == 1
    snap = decode_snapshot(correction[0]["value"].encode("utf-8"))
    assert snap.values == {"code": corrected}   # the device learns its new code (decoded, not a substring)
    assert count(env, SyncConflict, SyncConflict.device_id == env.adm,
                 SyncConflict.status == "pending") == 1                 # the conflict still waits


def test_device_counter_reuse_after_its_own_restore_is_safe(env):
    """C9: the device's own database was restored from an older backup, so its
    counter goes backwards. Identical re-sent rows are no-op duplicates; the same
    counter with different content refuses the whole session. Neither path may
    double-apply or silently change the row."""
    d = Dev(env.adm)
    rows1 = [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Anna"),
             d.row("set", "employees", env.emp_uid, "full_name", "Anna", "Anna M")]
    assert push(env, env.adm, rows1).json()["outcome"] == "applied"
    assert full_name(env) == "Anna M"
    imported = count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm)

    replay = Dev(env.adm)   # restored device: the same deterministic chain from genesis
    rows_same = [replay.row("set", "employees", env.emp_uid, "full_name", "Ann", "Anna"),
                 replay.row("set", "employees", env.emp_uid, "full_name", "Anna", "Anna M")]
    r2 = push(env, env.adm, rows_same)
    assert r2.status_code == 200 and r2.json()["outcome"] == "applied" and r2.json()["conflicts"] == 0
    assert full_name(env) == "Anna M"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == imported

    forked = Dev(env.adm)   # restored, then a DIFFERENT edit reusing counter 1
    r3 = push(env, env.adm, [forked.row("set", "employees", env.emp_uid, "full_name", "Ann", "Forked")])
    assert r3.status_code == 422 and r3.json()["reason"] == "session_not_acceptable"
    assert full_name(env) == "Anna M"
    with env.factory() as db:
        assert db.scalars(select(Employee.position).where(Employee.sync_uid == env.emp_uid)).one() == "clerk"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == imported


def test_push_with_a_pre_decision_base_conflicts_after_the_decision(env):
    """A5 (boundary): once the administrator accepts a conflict and the row moves,
    a device pushing the same field from the pre-decision base conflicts; the
    decided value is never overwritten."""
    a = Dev(env.adm)
    r1 = push(env, env.adm, [a.row("set", "employees", env.emp_uid, "full_name", "Stranger", "Anna")])
    assert r1.json()["conflicts"] == 1
    with env.factory() as db:
        cid = db.scalars(select(SyncConflict.id).where(SyncConflict.device_id == env.adm)).one()

        def apply_op(db, op, as_decided=False):
            assert as_decided
            db.execute(Employee.__table__.update().where(
                Employee.sync_uid == op.uid).values(
                full_name=value_of(op.new_value, op.entity, op.uid, op.field)))
        decided = apply_decision(db, cid, decision="accept", decided_by="admin",
                                 apply_op=apply_op, now=T0)
        db.commit()
        assert decided.status == "accepted"
    assert full_name(env) == "Anna"

    r2 = push(env, env.adm, [a.row("set", "employees", env.emp_uid, "full_name", "Ann", "Annabelle")])
    assert r2.json()["outcome"] == "applied" and r2.json()["conflicts"] == 1
    assert full_name(env) == "Anna"   # the accepted decision stands
    assert count(env, SyncConflict, SyncConflict.device_id == env.adm,
                 SyncConflict.status == "pending") == 1


def test_sync_is_refused_while_a_restore_holds_the_gate(env, monkeypatch):
    """R1 (rule 9 family): while the main device is being restored, sync requests
    stop at the restore gate with 503 and nothing is applied from half-restored
    data; the same session goes through once the restore finishes."""
    import app.restore_lock as restore_lock
    monkeypatch.setattr(restore_lock, "GATE_ACQUIRE_TIMEOUT", 0.4)
    monkeypatch.setattr(restore_lock, "GATE_POLL_INTERVAL", 0.05)
    d = Dev(env.adm)
    rows = [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Anna")]
    body = dict(protocol_version=1, device_epoch=None, device_last_synced_counter=0, rows=rows)
    headers = {"X-Sync-Device": env.adm, "Authorization": "Bearer tok-" + env.adm}
    holder = restore_lock.open_direct_connection(autocommit=False)
    try:
        holder.execute("SELECT pg_advisory_xact_lock(%s)", (restore_lock.RESTORE_LOCK_KEY,))
        with TestClient(app) as c:
            r = c.post("/sync/push", json=body, headers=headers)
        assert r.status_code == 503 and r.headers.get("retry-after") == "5"
        assert full_name(env) == "Ann"   # nothing applied during the restore
    finally:
        holder.close()
    r2 = push(env, env.adm, rows)
    assert r2.status_code == 200 and r2.json()["outcome"] == "applied"
    assert full_name(env) == "Anna"


def test_a5_push_over_a_decided_row_conflicts_when_the_writer_rechecks_the_base():
    """A5 (fixed): the writer re-verifies the plan-time base inside its UPDATE
    (compare-and-set per row). With the read and the write pried apart by a
    TEST-ONLY hook (a wrapper around build_context that waits for the decision to
    commit; product code is not changed), a push racing an accepted decision now
    CONFLICTS with reason "same_field_changed" (the name the planner gives the same shape)
    and the accepted value stands."""
    import app.sync_push_routes as push_routes
    real_build_context = push_routes.build_context
    tag = uuid.uuid4().hex[:8]
    adm, main_id = "a5-adm-" + tag, "a5-main-" + tag
    with SessionLocal() as db:
        dept = Department(name="a5-" + tag, active=True)
        db.add(dept)
        db.flush()
        emp = Employee(code="A5" + tag, full_name="A5 " + tag, department_id=dept.id, position="clerk",
                       hire_date=date(2024, 1, 1), basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        db.add(emp)
        db.add(SyncDeviceState(device_id=adm, role="system_admin",
                               credential_hash=hash_token("tok-" + adm)))
        db.commit()
        uid = emp.sync_uid

    race_app = FastAPI()

    def override_get_db():
        with SessionLocal() as db:
            yield db

    race_app.dependency_overrides[get_db] = override_get_db
    register_sync_push_routes(race_app, enabled=True, main_device_id=main_id)
    hdr = {"X-Sync-Device": adm, "Authorization": "Bearer tok-" + adm}
    built, decision_done, results = threading.Event(), threading.Event(), {}
    try:
        d1 = Dev(adm)   # seed a committed conflict: stale edit manager->senior
        with TestClient(race_app) as c:
            r = c.post("/sync/push", headers=hdr, json=dict(
                protocol_version=1, device_epoch=None, device_last_synced_counter=0,
                rows=[d1.row("set", "employees", uid, "full_name", "Stale Name", "Accepted Name")]))
        assert r.json()["conflicts"] == 1

        def hooked(*args, **kwargs):
            out = real_build_context(*args, **kwargs)
            built.set()
            assert decision_done.wait(timeout=20)
            return out

        def go():   # continues the chain: valid edit clerk->chief on the pre-decision base
            d2 = Dev(adm)
            d2.counter, d2.prev = d1.counter, d1.prev
            with TestClient(race_app) as c:
                results["r"] = c.post("/sync/push", headers=hdr, json=dict(
                    protocol_version=1, device_epoch=None, device_last_synced_counter=1,
                    rows=[d2.row("set", "employees", uid, "full_name", "A5 " + tag, "Race Name")]))

        push_routes.build_context = hooked
        thread = threading.Thread(target=go)
        thread.start()
        assert built.wait(timeout=20)
        with SessionLocal() as db:   # the administrator accepts while the push waits
            cid = db.scalars(select(SyncConflict.id).where(SyncConflict.device_id == adm)).one()

            def apply_op(db, op, as_decided=False):
                assert as_decided
                db.execute(Employee.__table__.update().where(Employee.sync_uid == op.uid).values(
                    full_name=value_of(op.new_value, op.entity, op.uid, op.field)))
            apply_decision(db, cid, decision="accept", decided_by="admin", apply_op=apply_op, now=T0)
            db.commit()
        decision_done.set()
        thread.join(timeout=60)
        assert not thread.is_alive()
        body = results["r"].json()
        assert body["outcome"] == "applied" and body["conflicts"] == 1, results["r"].text
        with SessionLocal() as db:
            final = db.scalars(select(Employee.full_name).where(Employee.sync_uid == uid)).one()
            moved = db.scalars(select(SyncConflict).where(
                SyncConflict.device_id == adm, SyncConflict.status == "pending",
                SyncConflict.reason == "same_field_changed")).one()
        assert final == "Accepted Name"   # the decision stands; the racing push conflicted
        assert moved.field == "full_name" and value_of(moved.main_value, "employees", uid,
                                                       "full_name") == "Accepted Name"
    finally:
        push_routes.build_context = real_build_context
        with SessionLocal() as db:
            from app.models import EmployeeChange
            emp_id = db.scalars(select(Employee.id).where(Employee.code == "A5" + tag)).one()
            db.execute(delete(EmployeeChange).where(EmployeeChange.employee_id == emp_id))
            db.execute(delete(SyncConflict).where(SyncConflict.device_id == adm))
            db.execute(delete(SyncDeviceState).where(SyncDeviceState.device_id == adm))
            db.execute(delete(Employee).where(Employee.id == emp_id))
            db.execute(delete(Department).where(Department.name == "a5-" + tag))
            db.commit()


def test_arabic_and_chinese_values_round_trip_through_push_and_pull(env):
    """Edge: values in the product's primary language (Arabic) and Chinese survive
    the snapshot codec, the change log and the pull export byte-for-byte."""
    ar_name = "قسم الاستقبال " + env.tag
    zh_name = "前台部门" + env.tag
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "departments", env.dept_uid, "name", "dept-" + env.tag, ar_name),
                            d.row("set", "employees", env.emp_uid, "full_name", "Ann", zh_name)])
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    with env.factory() as db:
        assert db.scalars(select(Department.name).where(Department.sync_uid == env.dept_uid)).one() == ar_name
        assert db.scalars(select(Employee.full_name).where(Employee.sync_uid == env.emp_uid)).one() == zh_name
    pulled = pull(env, env.fin, since=0).json()
    by_key = {(row["entity"], row["uid"], row["field"]): row["value"] for row in pulled["rows"]}
    assert ar_name in by_key[("departments", env.dept_uid, "name")]        # codec payload, exact text inside
    assert zh_name in by_key[("employees", env.emp_uid, "full_name")]


def test_national_id_and_fingerprint_reach_every_role_on_pull_q3(env):
    """Q3 (Mo, 29 Nov 2026, his choice against the written recommendation): national id and
    fingerprint number sync to ALL devices. A main-origin change to either field appears with
    its value in the pull of the administrator, the finance AND the assistant device."""
    from app.sync_change_log import record_change, stamp_main_seq
    with env.factory() as db:
        rows = [record_change(db, device_id=env.main_id, entity="employees", uid=env.emp_uid,
                              field="national_id", old=None, new="29801010101011", local_time=T0),
                record_change(db, device_id=env.main_id, entity="employees", uid=env.emp_uid,
                              field="fingerprint_id", old=None, new="FP-9", local_time=T0)]
        stamp_main_seq(db, rows)
        db.commit()
    for dev in (env.adm, env.fin, env.asst):
        r = pull(env, dev)
        assert r.status_code == 200, dev
        assert "29801010101011" in r.text and "FP-9" in r.text, dev


def test_q4_main_only_message_exists_in_three_languages():
    """Q4: the device-facing message for a main-only field edit exists in Arabic (primary),
    English and Chinese, and the translations carry no Arabic letters. The Arabic key is the
    writer's MAIN_ONLY_EDIT_MESSAGE, which sync_push_routes wires into the returned response -
    the message is not an orphaned dictionary entry."""
    import app.i18n as i18n
    from app.sync_apply_writer import MAIN_ONLY_EDIT_MESSAGE
    key = MAIN_ONLY_EDIT_MESSAGE
    assert key == "الوظيفة والقسم وساعات العمل اليومية تعدل من الجهاز الرئيسي فقط"
    assert i18n.EN.get(key) == "Position, department and daily hours are edited on the main device only"
    zh = i18n.ZH.get(key)
    assert zh, "Chinese translation missing"
    for text in (i18n.EN[key], zh):
        assert not any("\u0600" <= ch <= "\u06ff" for ch in text), text


def test_authenticated_read_lock_itself_refuses_during_a_restore(env):
    """S4 (reviewer 5): the restore gate is enforced at THREE layers - the outermost ASGI
    middleware (holds a shared lock for the whole request, waits, then 503s), credential writes
    (exclusive xact lock, wait out the restore), and acquire_authenticated_read_lock itself
    (shared try-lock during authentication, refuses promptly when a restore owns the gate). R1
    exercises the middleware layer, so disabling the shared-lock check inside this function
    still passed it; this test drives the function directly and kills that mutant."""
    from fastapi import HTTPException
    import app.restore_lock as restore_lock
    from app.db import SessionLocal
    holder = restore_lock.open_direct_connection(autocommit=True)
    try:
        holder.execute("SELECT pg_advisory_lock(%s)", (restore_lock.RESTORE_LOCK_KEY,))
        with SessionLocal() as db:
            with pytest.raises(HTTPException) as err:
                restore_lock.acquire_authenticated_read_lock(db)
            assert err.value.status_code == 503
    finally:
        holder.close()


def test_pull_epoch_boundary(env):
    """Edge: the pull refuses a device_epoch that differs from the main epoch (409
    epoch_mismatch), accepts an exact match, and a missing device_epoch is refused once the
    main HAS an epoch. The restore_epoch row is restored to its prior state at the end."""
    from app.models import SystemSetting
    with env.factory() as db:
        old = db.scalars(select(SystemSetting).where(SystemSetting.key == "restore_epoch")).first()
        old_value = old.value if old else None
        if old:
            db.delete(old)
            db.commit()
    try:
        r = pull(env, env.fin)
        assert r.status_code == 200   # no epoch row, no device_epoch: both None
        with TestClient(app) as c:
            hdr = {"X-Sync-Device": env.fin, "Authorization": "Bearer tok-" + env.fin}
            stale = c.get("/sync/pull", params={"since": 0, "device_epoch": "9-zzz"}, headers=hdr)
            assert stale.status_code == 409 and stale.json()["detail"] == "epoch_mismatch"
        with env.factory() as db:
            db.add(SystemSetting(key="restore_epoch", value="7-abc", updated_by="test"))
            db.commit()
        with TestClient(app) as c:
            hdr = {"X-Sync-Device": env.fin, "Authorization": "Bearer tok-" + env.fin}
            wrong = c.get("/sync/pull", params={"since": 0, "device_epoch": "7-xyz"}, headers=hdr)
            assert wrong.status_code == 409      # same number, different text: still a mismatch
            bare = c.get("/sync/pull", params={"since": 0}, headers=hdr)
            assert bare.status_code == 409       # a device that never saw the epoch is refused too
            exact = c.get("/sync/pull", params={"since": 0, "device_epoch": "7-abc"}, headers=hdr)
            assert exact.status_code == 200
    finally:
        with env.factory() as db:
            row = db.scalars(select(SystemSetting).where(SystemSetting.key == "restore_epoch")).first()
            if row:
                db.delete(row)
            if old_value is not None:
                db.add(SystemSetting(key="restore_epoch", value=old_value, updated_by="test"))
            db.commit()


def test_pull_since_is_a_sequence_threshold_and_ahead_of_main_is_refused(env):
    """Edge: since=N returns only rows with main_seq > N (a row AT N is not re-sent), since
    exactly at the top is an empty page with has_more False, and since ahead of the main log
    is 409 (device ahead of this main, for example after a restore)."""
    from app.sync_change_log import record_change, stamp_main_seq
    with env.factory() as db:
        rows = [record_change(db, device_id=env.main_id, entity="employees", uid=env.emp_uid,
                              field="full_name", old="Ann", new="Edge%d" % i, local_time=T0)
                for i in range(2)]
        stamp_main_seq(db, rows)
        db.commit()
        first_seq, top = rows[0].main_seq, rows[-1].main_seq
    with TestClient(app) as c:
        hdr = {"X-Sync-Device": env.adm, "Authorization": "Bearer tok-" + env.adm}
        at = c.get("/sync/pull", params={"since": first_seq}, headers=hdr).json()
        assert all(r["main_seq"] > first_seq for r in at["rows"])
        assert first_seq not in [r["main_seq"] for r in at["rows"]]
        top_page = c.get("/sync/pull", params={"since": top}, headers=hdr).json()
        assert top_page["rows"] == [] and top_page["has_more"] is False
        ahead = c.get("/sync/pull", params={"since": top + 1000}, headers=hdr)
        assert ahead.status_code == 409


def test_assistant_create_session_touching_an_existing_employee_is_refused_whole(env):
    """Edge (Q4 family): an assistant session that creates an incomplete employee AND edits the
    department of an existing one is refused by name (employee_edit_not_allowed) and imports
    nothing - the legitimate create does not slip through inside a mixed session."""
    asst, u = Dev(env.asst), str(uuid.uuid4())
    rows = [asst.row("create", "employees", u)]
    for f, v in [("code", "MX" + uuid.uuid4().hex[:4]), ("full_name", "Mixed Session"),
                 ("department_uid", env.dept_uid), ("nationality", "egyptian"),
                 ("hire_date", date(2026, 5, 1)), ("status", "incomplete")]:
        rows.append(asst.row("set", "employees", u, f, None, v))
    rows.append(asst.row("set", "employees", env.emp_uid, "department_uid", env.dept_uid,
                         str(uuid.uuid4())))
    r = push(env, env.asst, rows)
    assert r.status_code == 422 and r.json()["reason"] == "employee_edit_not_allowed"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.asst) == 0
    with env.factory() as db:
        assert db.scalars(select(Employee).where(Employee.sync_uid == u)).first() is None




def test_pull_never_echoes_the_pulling_devices_own_rows(env):
    """Edge: an APPLIED pushed row is stamped and reaches every other device, but never the
    sender's own wire. (Seeds the business row through the push itself so the base matches;
    an earlier draft seeded only the log via record_change and the push conflicted - a
    conflicted row is never stamped, which is B4's design, not a bug.)"""
    from app.sync_change_log import record_change, stamp_main_seq
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Device Edit")])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0
    with env.factory() as db:
        imported = db.scalars(select(SyncChangeLog).where(
            SyncChangeLog.uid == env.emp_uid,
            SyncChangeLog.origin_device_id == env.adm)).all()
        assert len(imported) == 1 and imported[0].main_seq is not None   # applied rows are numbered
        after = record_change(db, device_id=env.main_id, entity="employees", uid=env.emp_uid,
                              field="full_name", old="Device Edit", new="Main After", local_time=T0)
        stamp_main_seq(db, [after])
        db.commit()
    own = pull(env, env.adm, since=0)
    assert own.status_code == 200
    assert "Main After" in own.text and "Device Edit" not in own.text    # stamped, still never echoed
    other = pull(env, env.fin, since=0)
    assert "Device Edit" in other.text and "Main After" in other.text    # everyone else receives it


def test_admin_device_edit_of_national_id_applies_and_propagates_q3(env):
    """Q3 push direction: an administrator device may EDIT national_id now (Q4 blocks only
    position/department/hours); the applied value lands on the employee and reaches every
    role's pull, the assistant included."""
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "national_id", None,
                                  "29801010101011")])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0, r.text
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() == "29801010101011"
    for dev in (env.fin, env.asst):
        body = pull(env, dev, since=0)
        assert "29801010101011" in body.text, dev


def test_national_id_push_is_validated_like_the_screens_q3(env):
    """Q3 follow-up (Mo, 29 Nov 2026, relayed via main): sync push validates national_id exactly
    like the screens. A structurally invalid value refuses the whole session (422,
    national_id_not_valid) carrying the screens' own message - already trilingual and pure in
    app/i18n.py - and nothing is stored. Clearing the field stays allowed, as on the screens."""
    d = Dev(env.adm)
    valid = "29801010101011"
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "national_id", None, valid)])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0, r.text

    # a refused row never reaches main's log, so it must not poison the next session's chain:
    # snapshot the chain tip before it and restore after (the device discards the refused row)
    tip = (d.counter, d.prev)
    bad = d.row("set", "employees", env.emp_uid, "national_id", valid, "123")
    r = push(env, env.adm, [bad])
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["outcome"] == "refused" and body["reason"] == "national_id_not_valid"
    from app.national_id import ERROR_MESSAGE
    assert body["detail"] == ERROR_MESSAGE
    # nothing stored: the employee keeps the valid value and the refused op never reaches the log
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() == valid
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm,
                 SyncChangeLog.origin_counter == bad["origin_counter"]) == 0
    # the refusal message is Arabic-primary with pure English and Chinese translations
    import app.i18n as i18n
    en, zh = i18n.EN.get(ERROR_MESSAGE), i18n.ZH.get(ERROR_MESSAGE)
    assert en and zh, "refusal message missing a translation"
    for text in (en, zh):
        assert not any("\u0600" <= ch <= "\u06ff" for ch in text), text

    # clearing the field (empty value) is allowed, like the screens' `.strip() or None`
    d.counter, d.prev = tip
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "national_id", valid, None)])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0, r.text
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() is None


def test_national_id_push_strips_before_validating_like_the_screens_q3(env):
    """Reviewer 7 on the Q3 validation patch: the screens strip national_id before validating
    (app/main.py employee forms), so the sync precheck does the same - a padded valid id is
    accepted, and a whitespace-only value is a clear, not a refusal."""
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "national_id", None,
                                  " 29801010101011")])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0, r.text
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "national_id",
                                  " 29801010101011", " ")])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0, r.text


def _a5_race(tag, extra_fields=()):
    """The A5 race end to end, committed fixtures and a real device chain: a stale full_name
    edit seeds a conflict; while the device's next session waits with its base read pried apart
    (a TEST-ONLY build_context hook; product code untouched), the administrator accepts; the
    racing push then meets the writer's compare-and-set. Returns (race response, follow-up
    namespace). Caller cleans up with _a5_cleanup."""
    import app.sync_push_routes as push_routes
    real_build_context = push_routes.build_context
    adm, main_id = "a5x-adm-" + tag, "a5x-main-" + tag
    with SessionLocal() as db:
        dept = Department(name="a5x-" + tag, active=True)
        db.add(dept)
        db.flush()
        emp = Employee(code="A5X" + tag, full_name="A5X " + tag, department_id=dept.id, position="clerk",
                       hire_date=date(2024, 1, 1), basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        db.add(emp)
        db.add(SyncDeviceState(device_id=adm, role="system_admin",
                               credential_hash=hash_token("tok-" + adm)))
        db.commit()
        uid = emp.sync_uid
    race_app = FastAPI()

    def override_get_db():
        with SessionLocal() as db:
            yield db

    race_app.dependency_overrides[get_db] = override_get_db
    register_sync_push_routes(race_app, enabled=True, main_device_id=main_id)
    hdr = {"X-Sync-Device": adm, "Authorization": "Bearer tok-" + adm}

    def push_rows(rows, synced):
        with TestClient(race_app) as c:
            return c.post("/sync/push", headers=hdr, json=dict(
                protocol_version=1, device_epoch=None, device_last_synced_counter=synced, rows=rows))

    built, decision_done, results = threading.Event(), threading.Event(), {}
    try:
        d1 = Dev(adm)   # seed a committed conflict: a stale full_name edit
        r = push_rows([d1.row("set", "employees", uid, "full_name", "Stale Name", "Accepted Name")], 0)
        assert r.json()["conflicts"] == 1

        def hooked(*args, **kwargs):
            out = real_build_context(*args, **kwargs)
            built.set()
            assert decision_done.wait(timeout=20)
            return out

        d2 = Dev(adm)   # continues the chain: a valid edit on the pre-decision base
        d2.counter, d2.prev = d1.counter, d1.prev
        rows = [d2.row("set", "employees", uid, "full_name", "A5X " + tag, "Race Name")]
        rows += [d2.row("set", "employees", uid, f, o, n) for f, o, n in extra_fields]

        def go():
            results["r"] = push_rows(rows, 1)

        push_routes.build_context = hooked
        thread = threading.Thread(target=go)
        thread.start()
        assert built.wait(timeout=20)
        with SessionLocal() as db:   # the administrator accepts while the push waits
            cid = db.scalars(select(SyncConflict.id).where(SyncConflict.device_id == adm)).one()

            def apply_op(db, op, as_decided=False):
                assert as_decided
                db.execute(Employee.__table__.update().where(Employee.sync_uid == op.uid).values(
                    full_name=value_of(op.new_value, op.entity, op.uid, op.field)))
            apply_decision(db, cid, decision="accept", decided_by="admin", apply_op=apply_op, now=T0)
            db.commit()
        decision_done.set()
        thread.join(timeout=60)
        assert not thread.is_alive()
        return results["r"], SimpleNamespace(uid=uid, adm=adm, d=d2, push=push_rows, tag=tag)
    finally:
        push_routes.build_context = real_build_context


def _a5_cleanup(ns):
    with SessionLocal() as db:
        from app.models import EmployeeChange
        emp_id = db.scalars(select(Employee.id).where(Employee.code == "A5X" + ns.tag)).one()
        db.execute(delete(EmployeeChange).where(EmployeeChange.employee_id == emp_id))
        db.execute(delete(SyncConflict).where(SyncConflict.device_id == ns.adm))
        db.execute(delete(SyncDeviceState).where(SyncDeviceState.device_id == ns.adm))
        db.execute(delete(Employee).where(Employee.id == emp_id))
        db.execute(delete(Department).where(Department.name == "a5x-" + ns.tag))
        db.commit()


def test_a5_device_continues_its_chain_after_a_base_moved_conflict():
    """Reviewer 7 on A5 v1: a moved row must still be IMPORTED into main's log (unstamped), or
    the device's next session chains on a row main never recorded and is refused forever
    (session_not_acceptable). The racing push conflicts; the follow-up session applies."""
    tag = uuid.uuid4().hex[:8]
    ns = None
    try:
        r, ns = _a5_race(tag)
        body = r.json()
        assert body["outcome"] == "applied" and body["conflicts"] == 1, r.text
        with SessionLocal() as db:   # the moved row: imported, never stamped (B4 unchanged)
            log = db.scalars(select(SyncChangeLog).where(
                SyncChangeLog.origin_device_id == ns.adm,
                SyncChangeLog.origin_counter == 2)).one()
            assert log.main_seq is None
        r3 = ns.push([ns.d.row("set", "employees", ns.uid, "phone", None, "01001234567")], 2)
        assert r3.json()["outcome"] == "applied" and r3.json()["conflicts"] == 0, r3.text
        with SessionLocal() as db:
            assert db.scalars(select(Employee.phone).where(
                Employee.sync_uid == ns.uid)).one() == "01001234567"
            assert db.scalars(select(Employee.full_name).where(
                Employee.sync_uid == ns.uid)).one() == "Accepted Name"
    finally:
        if ns is not None:
            _a5_cleanup(ns)


def test_a5_mixed_session_applies_the_valid_op_and_conflicts_the_raced_one():
    """Reviewer 7 on A5 v1: a session mixing a raced op (counter 2) with a valid op (counter 3)
    must not lose the valid one: applied with one conflict, the valid value lands, the decided
    value stands, and both rows import so the chain continues."""
    tag = uuid.uuid4().hex[:8]
    ns = None
    try:
        r, ns = _a5_race(tag, extra_fields=[("phone", None, "01009876543")])
        body = r.json()
        assert body["outcome"] == "applied" and body["conflicts"] == 1, r.text
        with SessionLocal() as db:
            assert db.scalars(select(Employee.phone).where(
                Employee.sync_uid == ns.uid)).one() == "01009876543"   # the valid op survived
            assert db.scalars(select(Employee.full_name).where(
                Employee.sync_uid == ns.uid)).one() == "Accepted Name"   # the decision stands
            moved = db.scalars(select(SyncConflict).where(
                SyncConflict.device_id == ns.adm, SyncConflict.status == "pending",
                SyncConflict.reason == "same_field_changed")).one()
            assert moved.field == "full_name"
            for counter in (2, 3):   # both rows imported; only the raced one unstamped
                row = db.scalars(select(SyncChangeLog).where(
                    SyncChangeLog.origin_device_id == ns.adm,
                    SyncChangeLog.origin_counter == counter)).one()
                assert (row.main_seq is None) == (counter == 2)
        r4 = ns.push([ns.d.row("set", "employees", ns.uid, "address", None, "1 Nile St")], 3)
        assert r4.json()["outcome"] == "applied" and r4.json()["conflicts"] == 0, r4.text
    finally:
        if ns is not None:
            _a5_cleanup(ns)


def _seed_employee(env, code, name, national_id=None, fingerprint_id=None):
    """A committed extra employee inside the outer-transaction fixture, like env's own seed."""
    with env.factory() as db:
        dept_id = db.scalars(select(Department.id).where(Department.name == "dept-" + env.tag)).one()
        emp = Employee(code=code, full_name=name, department_id=dept_id, position="clerk",
                       hire_date=date(2024, 1, 1), basic_salary=Decimal("5000"),
                       daily_hours=Decimal("8"), national_id=national_id,
                       fingerprint_id=fingerprint_id)
        db.add(emp)
        db.flush()
        uid = emp.sync_uid
        db.commit()
    return uid


def test_unique_collision_becomes_a_conflict_and_the_chain_continues(env):
    """Review finding (relayed via main, 29 Nov 2026): a device value colliding with a UNIQUE field of ANOTHER record
    (national_id here) wedged the device - every retry 409'd, even after the operator entered a
    corrected value as a NEW row. Now the colliding op is a recorded unique_collision conflict
    (imported unstamped, like a moved base), the valid ops of the same session still apply, the
    device chains on, and the corrected value applies as a new row."""
    taken = "29801010101011"
    _seed_employee(env, "B" + env.tag, "Bee", national_id=taken)
    d = Dev(env.adm)
    hit = d.row("set", "employees", env.emp_uid, "national_id", None, taken)
    ok = d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Zed")
    r = push(env, env.adm, [hit, ok])
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    assert r.json()["conflicts"] == 1, r.text
    # the valid sibling op applied; the colliding field kept main's value
    assert full_name(env) == "Zed"
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() is None
        c = db.scalars(select(SyncConflict).where(SyncConflict.device_id == env.adm)).one()
        assert c.reason == "unique_collision" and c.field == "national_id"
        assert c.origin_counter == hit["origin_counter"] and c.uid == env.emp_uid
        assert c.status == "pending"
        # imported unstamped like a moved row; the applied sibling is stamped
        log = {row.origin_counter: row for row in db.scalars(
            select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.adm))}
        assert log[hit["origin_counter"]].main_seq is None
        assert log[ok["origin_counter"]].main_seq is not None
    # the device chains on and the corrected value arrives as a NEW row: it applies
    fixed = d.row("set", "employees", env.emp_uid, "national_id", None, "29801010101022")
    r = push(env, env.adm, [fixed])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 0, r.text
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() == "29801010101022"
        assert db.scalars(select(SyncChangeLog.main_seq).where(
            SyncChangeLog.origin_device_id == env.adm,
            SyncChangeLog.origin_counter == fixed["origin_counter"])).one() is not None
    # and the correction propagates to the other roles on pull
    assert "29801010101022" in pull(env, env.fin, since=0).text


def test_unique_collision_on_an_existing_record_keeps_the_earlier_valid_row_stamped(env):
    """Reviewer 2 on delta v3 (relayed via main, 29 Nov 2026): the v3 consumption of a failed
    record's earlier rows is gated on the record having been created in this same session.
    On a PRE-EXISTING employee, a valid earlier set followed by a colliding national_id set
    must leave the earlier row applied AND stamped (kills 'created_here removed/widened'
    mutants), while the colliding row is an unstamped unique_collision conflict."""
    taken = "29801010101011"
    _seed_employee(env, "B" + env.tag, "Bee", national_id=taken)
    d = Dev(env.adm)
    ok = d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Zed")
    hit = d.row("set", "employees", env.emp_uid, "national_id", None, taken)
    r = push(env, env.adm, [ok, hit])
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    assert r.json()["conflicts"] == 1, r.text
    # the earlier row applied; the colliding field kept main's value
    assert full_name(env) == "Zed"
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() is None
        c = db.scalars(select(SyncConflict).where(SyncConflict.device_id == env.adm)).one()
        assert c.reason == "unique_collision" and c.field == "national_id"
        assert c.origin_counter == hit["origin_counter"] and c.uid == env.emp_uid
        log = {row.origin_counter: row for row in db.scalars(
            select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.adm))}
        assert log[ok["origin_counter"]].main_seq is not None     # earlier row stamped
        assert log[hit["origin_counter"]].main_seq is None        # colliding row unstamped
    # the earlier row reaches other devices on pull; the colliding row never does
    body = pull(env, env.fin, since=0)
    assert body.status_code == 200
    decoded = [json.loads(row["value"]) for row in body.json()["rows"]
               if row.get("uid") == env.emp_uid and row.get("field") == "full_name"]
    assert [d["values"]["full_name"]["v"] for d in decoded] == ["Zed"]
    assert [row for row in body.json()["rows"]
            if row.get("uid") == env.emp_uid and row.get("field") == "national_id"] == []


def test_unique_collision_records_each_colliding_op_and_applies_the_rest(env):
    """Two colliding unique ops in one session (different fields, different target records):
    both are recorded unique_collision, both imported unstamped, and the valid op still applies."""
    _seed_employee(env, "B" + env.tag, "Bee", national_id="29801010101011")
    fp = "fp-taken-" + env.tag
    _seed_employee(env, "D" + env.tag, "Dee", fingerprint_id=fp)
    uid_c = _seed_employee(env, "C" + env.tag, "Cee")
    d = Dev(env.adm)
    hit1 = d.row("set", "employees", env.emp_uid, "national_id", None, "29801010101011")
    hit2 = d.row("set", "employees", uid_c, "fingerprint_id", None, fp)
    ok = d.row("set", "employees", uid_c, "full_name", "Cee", "Ciel")
    r = push(env, env.adm, [hit1, hit2, ok])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 2, r.text
    with env.factory() as db:
        assert db.scalars(select(Employee.full_name).where(
            Employee.sync_uid == uid_c)).one() == "Ciel"
        reasons = db.scalars(select(SyncConflict.reason).where(
            SyncConflict.device_id == env.adm)).all()
        assert sorted(reasons) == ["unique_collision", "unique_collision"]
        stamped = {row.origin_counter: row.main_seq for row in db.scalars(
            select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.adm))}
        assert stamped[hit1["origin_counter"]] is None
        assert stamped[hit2["origin_counter"]] is None
        assert stamped[ok["origin_counter"]] is not None


def test_a_non_unique_database_error_still_refuses_the_whole_session(env):
    """Only SQLSTATE 23505 becomes a conflict. A CHECK violation (prior_insurance_years < 0 passes
    the type check but breaks ck_employee_prior_insurance_nonnegative at the write) still refuses
    the session 409 database_rejected_a_value, rolls back even the valid op before it, and imports
    nothing - the physical-failure behavior is unchanged."""
    d = Dev(env.adm)
    ok = d.row("set", "employees", env.emp_uid, "full_name", "Ann", "Zed")
    bad = d.row("set", "employees", env.emp_uid, "full_name", "Zed", "Probe Name")
    # Changed with the insurance entries patch: the old probe (prior_insurance_years < 0) is now refused by name before any
    # write (insurance_fields_main_only, covered in test_insurance_sync_writer). The writer pre-validates every other
    # pushable employees field, so this replacement adds a temporary CHECK on a pushable field and pushes a value the
    # writer accepts but the database rejects (the same physical-failure path). The constraint is removed afterwards.
    from sqlalchemy import text as _t
    with env.factory() as db:
        db.execute(_t("ALTER TABLE employees ADD CONSTRAINT ck_probe_name CHECK (full_name IS DISTINCT FROM 'Probe Name')"))
        db.commit()
    try:
        r = push(env, env.adm, [ok, bad])
    finally:
        with env.factory() as db:
            db.execute(_t("ALTER TABLE employees DROP CONSTRAINT IF EXISTS ck_probe_name"))
            db.commit()
    assert r.status_code == 409, r.text
    assert r.json()["outcome"] == "refused" and r.json()["reason"] == "database_rejected_a_value", r.text
    assert full_name(env) == "Ann"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == 0
    assert count(env, SyncConflict, SyncConflict.device_id == env.adm) == 0


def test_unique_collision_leaves_the_planned_base_for_the_next_op(env):
    """A colliding op must not poison the A5 base map: a later op on the SAME field in the same
    session still builds on the planned base, applies, and the field ends with the later value.
    (The device believed its first write landed, so its second row's old value names the first
    write; main applies the second against the real base.)"""
    taken = "29801010101011"
    _seed_employee(env, "B" + env.tag, "Bee", national_id=taken)
    d = Dev(env.adm)
    hit = d.row("set", "employees", env.emp_uid, "national_id", None, taken)
    fixed = d.row("set", "employees", env.emp_uid, "national_id", taken, "29801010101022")
    r = push(env, env.adm, [hit, fixed])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 1, r.text
    with env.factory() as db:
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() == "29801010101022"
        stamped = {row.origin_counter: row.main_seq for row in db.scalars(
            select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.adm))}
        assert stamped[hit["origin_counter"]] is None
        assert stamped[fixed["origin_counter"]] is not None


def test_unique_collision_main_value_is_the_target_records_base(env):
    """The conflict's main_value is the TARGET record's plan-time base (encoded exactly like a
    planner conflict), never None when a base exists and never the device's new value: the
    administrator reviewing the conflict sees what main actually holds for that field."""
    taken, base = "29801010101011", "29801010101033"
    _seed_employee(env, "B" + env.tag, "Bee", national_id=taken)
    with env.factory() as db:
        emp = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        emp.national_id = base
        db.commit()
    d = Dev(env.adm)
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "national_id", base, taken)])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 1, r.text
    with env.factory() as db:
        c = db.scalars(select(SyncConflict).where(SyncConflict.device_id == env.adm)).one()
        assert c.main_value == _encode("employees", env.emp_uid, "national_id", base)
        assert c.main_value is not None and c.main_value != c.device_new_value
        assert db.scalars(select(Employee.national_id).where(
            Employee.sync_uid == env.emp_uid)).one() == base   # main never moved


def test_device_cannot_create_leave_type_without_chinese_name(env):
    """The screen requires Arabic, English and Chinese on a new leave type (1 Dec 2026); a device may not create less."""
    from app.models import LeaveType
    d = Dev(env.adm)
    no_zh_uid = str(uuid.uuid4())
    r = push(env, env.adm, [d.row("create", "leave_types", no_zh_uid),
                            d.row("set", "leave_types", no_zh_uid, "code", None, "NZH-" + env.tag),
                            d.row("set", "leave_types", no_zh_uid, "name_ar", None, "بدون"),
                            d.row("set", "leave_types", no_zh_uid, "name_en", None, "NoZh")])
    assert r.json()["outcome"] == "refused" and r.json()["reason"] == "leave_type_text_invalid", r.text
    with env.factory() as db:
        assert db.scalars(select(LeaveType).where(LeaveType.sync_uid == no_zh_uid)).first() is None


def test_failed_create_insert_consumes_later_rows_as_conflicts(env):
    """Forgiving (reviewer 2 decision, 29 Nov 2026, relayed via main; a design choice, NOT a Mo
    decision): when a create's insert collides with a unique rule, the op becomes a
    unique_collision conflict AND later rows for the same new record in the same session are
    consumed as unique_collision conflicts too - the session applies, the consumed rows import
    unstamped, the device chain continues, and the operator re-enters the record as a NEW row."""
    from app.models import LeaveType
    with env.factory() as db:
        db.add(LeaveType(code="ANN-" + env.tag, name_ar="سنوية", name_en="Annual"))
        db.commit()
    d = Dev(env.adm)
    new_uid = str(uuid.uuid4())
    rows = [d.row("create", "leave_types", new_uid),
            d.row("set", "leave_types", new_uid, "code", None, "ANN-" + env.tag),   # collides with the seeded leave type
            d.row("set", "leave_types", new_uid, "name_ar", None, "عارضة"),
            d.row("set", "leave_types", new_uid, "name_en", None, "Casual"),        # insert happens here and fails
            d.row("set", "leave_types", new_uid, "name_zh", None, "临时")]           # follow-up on the same new uid
    r = push(env, env.adm, rows)
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 5, r.text
    with env.factory() as db:
        assert db.scalars(select(LeaveType).where(LeaveType.sync_uid == new_uid)).first() is None
        cs = {c.origin_counter: c for c in db.scalars(
            select(SyncConflict).where(SyncConflict.device_id == env.adm))}
        # the WHOLE record is consumed: create marker, the accumulated sets, the failed insert op
        # and the follow-up - all unique_collision, all imported unstamped, so no set-row for a
        # record main never inserted can stop another device's pull page (reviewer 2 on delta v2)
        assert set(cs) == {row["origin_counter"] for row in rows}
        assert {c.reason for c in cs.values()} == {"unique_collision"}
        stamped = {row.origin_counter: row.main_seq for row in db.scalars(
            select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.adm))}
        assert set(stamped) == {row["origin_counter"] for row in rows}
        assert all(seq is None for seq in stamped.values())
    # another device pulls the page after the forgiving session: it applies, nothing of the failed record
    pulled = pull(env, env.fin, since=0)
    assert pulled.status_code == 200, pulled.text
    assert [r for r in pulled.json()["rows"] if r.get("uid") == new_uid] == []
    # the chain continues: the operator re-enters the record as a NEW row (new uid), and it applies
    retry_uid = str(uuid.uuid4())
    r2 = push(env, env.adm, [d.row("create", "leave_types", retry_uid),
                             d.row("set", "leave_types", retry_uid, "code", None, "CSL-" + env.tag),
                             d.row("set", "leave_types", retry_uid, "name_ar", None, "عارضة"),
                             d.row("set", "leave_types", retry_uid, "name_en", None, "Casual"),
                             d.row("set", "leave_types", retry_uid, "name_zh", None, "临时")])
    assert r2.json()["outcome"] == "applied" and r2.json()["conflicts"] == 0, r2.text
    with env.factory() as db:
        assert db.scalars(select(LeaveType).where(LeaveType.sync_uid == retry_uid)).first() is not None


def test_failed_employee_insert_consumes_later_rows_as_conflicts(env, monkeypatch):
    """Employee twin of the forgiving rule. An employee-create insert cannot collide through the
    API today (duplicate codes are renumbered by rule 7 and national_id is not an assistant create
    field), so the unique failure is forced at _insert_incomplete_employee to pin the same
    pending-drop + consume behavior on the EMPLOYEE insert path."""
    import app.sync_apply_writer as writer
    from sqlalchemy.exc import IntegrityError

    class _Orig:
        sqlstate = "23505"

    real_insert = writer._insert_incomplete_employee

    def boom(db, op, uid, values):
        raise IntegrityError("INSERT INTO employees", {}, _Orig())

    monkeypatch.setattr(writer, "_insert_incomplete_employee", boom)
    from app.models import EmployeeCodeCounter
    with env.factory() as db:
        top = db.scalar(select(EmployeeCodeCounter.last_number).where(EmployeeCodeCounter.id == 1)) or 0
    next_code = "MY-%04d" % (top + 1)   # the failed insert never advances the counter, so the retry reuses it
    d = Dev(env.asst)
    uid = str(uuid.uuid4())
    rows = [d.row("create", "employees", uid),
            d.row("set", "employees", uid, "code", None, next_code),
            d.row("set", "employees", uid, "full_name", None, "New Hire"),
            d.row("set", "employees", uid, "department_uid", None, env.dept_uid),
            d.row("set", "employees", uid, "hire_date", None, date(2026, 5, 1)),   # insert fails here
            d.row("set", "employees", uid, "nationality", None, "egyptian")]        # follow-up on the same new uid
    r = push(env, env.asst, rows)
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 6, r.text
    with env.factory() as db:
        assert db.scalars(select(Employee).where(Employee.sync_uid == uid)).first() is None
        cs = {c.origin_counter: c for c in db.scalars(
            select(SyncConflict).where(SyncConflict.device_id == env.asst))}
        assert set(cs) == {row["origin_counter"] for row in rows}
        assert {c.reason for c in cs.values()} == {"unique_collision"}
        stamped = {row.origin_counter: row.main_seq for row in db.scalars(
            select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.asst))}
        assert set(stamped) == {row["origin_counter"] for row in rows}
        assert all(seq is None for seq in stamped.values())
    pulled = pull(env, env.fin, since=0)
    assert pulled.status_code == 200, pulled.text
    assert [r for r in pulled.json()["rows"] if r.get("uid") == uid] == []
    # the chain continues once the insert works again: the record is re-entered as a NEW row
    monkeypatch.setattr(writer, "_insert_incomplete_employee", real_insert)
    retry_uid = str(uuid.uuid4())
    r2 = push(env, env.asst, [d.row("create", "employees", retry_uid),
                              d.row("set", "employees", retry_uid, "code", None, next_code),
                              d.row("set", "employees", retry_uid, "full_name", None, "New Hire"),
                              d.row("set", "employees", retry_uid, "department_uid", None, env.dept_uid),
                              d.row("set", "employees", retry_uid, "hire_date", None, date(2026, 5, 1))])
    assert r2.json()["outcome"] == "applied" and r2.json()["conflicts"] == 0, r2.text
    with env.factory() as db:
        assert db.scalars(select(Employee).where(Employee.sync_uid == retry_uid)).first() is not None
