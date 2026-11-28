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


def pull(env, device, since=0):
    with TestClient(app) as c:
        return c.get("/sync/pull", params={"since": since},
                     headers={"X-Sync-Device": device, "Authorization": "Bearer tok-" + device})


def count(env, model, *where):
    with env.factory() as db:
        return db.scalar(select(func.count()).select_from(model).where(*where))


def position(env):
    with env.factory() as db:
        return db.scalars(select(Employee.position).where(Employee.sync_uid == env.emp_uid)).one()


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
    ok = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "position",
                                   "clerk", "senior")])
    assert ok.status_code == 200 and ok.json()["outcome"] == "applied"
    assert position(env) == "senior"
    imported = count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm)
    assert imported == 1
    with env.factory() as db:
        revoke_with_credential(db, device_id=env.adm, revoked_by="admin", now=T0)
        db.commit()
    refused = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "position",
                                        "senior", "chief")])
    assert refused.status_code == 401
    assert position(env) == "senior"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == imported
    assert count(env, SyncConflict, SyncConflict.device_id == env.adm) == 0


def test_conflict_content_never_reaches_a_device(env):
    """B4: a pending conflict holds both values for the administrator; no device
    ever receives the conflicting value, whatever its role."""
    d = Dev(env.adm)  # stale base ("manager") -> conflict, row untouched
    r = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "position",
                                  "manager", "senior")])
    assert r.json()["outcome"] == "applied" and r.json()["conflicts"] == 1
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
    """C5: a session of exactly MAX_ROWS applies; MAX_ROWS + 1 is refused whole
    and imports nothing."""
    d = Dev(env.adm)
    name = "dept-" + env.tag
    rows = [d.row("set", "departments", env.dept_uid, "name", name, name)
            for _ in range(MAX_ROWS)]
    r = push(env, env.adm, rows)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    assert r.json()["last_counter"] == MAX_ROWS
    over = [d.row("set", "departments", env.dept_uid, "name", name, name)
            for _ in range(MAX_ROWS + 1)]
    r2 = push(env, env.adm, over)
    assert r2.status_code == 422 and r2.json()["reason"] == "body_not_acceptable"
    assert count(env, SyncChangeLog, SyncChangeLog.origin_device_id == env.adm) == MAX_ROWS


def test_conflict_storm_same_field_stays_decidable(env):
    """B5: two stale edits of one field from one device both wait as distinct
    conflicts; the row never moves until the administrator decides each one."""
    d = Dev(env.adm)
    r1 = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "position",
                                   "manager", "senior")])
    r2 = push(env, env.adm, [d.row("set", "employees", env.emp_uid, "position",
                                   "boss", "chief")])
    assert r1.json()["conflicts"] == 1 and r2.json()["conflicts"] == 1
    assert position(env) == "clerk"
    with env.factory() as db:
        conflicts = db.scalars(select(SyncConflict).where(
            SyncConflict.device_id == env.adm).order_by(SyncConflict.id)).all()
        assert len(conflicts) == 2 and all(c.status == "pending" for c in conflicts)
        first_id, second_id = conflicts[0].id, conflicts[1].id

        def apply_op(db, op, as_decided=False):
            assert as_decided
            value = value_of(op.new_value, op.entity, op.uid, op.field)
            db.execute(Employee.__table__.update().where(
                Employee.sync_uid == op.uid).values(position=value))

        first = apply_decision(db, first_id, decision="accept",
                               decided_by="admin", apply_op=apply_op, now=T0)
        db.commit()
        assert first.status == "accepted"
    assert position(env) == "senior"
    with env.factory() as db:
        second = apply_decision(db, second_id, decision="reject",
                                decided_by="admin", apply_op=apply_op, now=T0)
        db.commit()
        assert second.status == "rejected"
    assert position(env) == "senior"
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
