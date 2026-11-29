"""Sync stage 4a: GET /sync/pull. Role-filtered, new values only, paged, own rows not echoed, ahead-of-main refused."""
import uuid
from decimal import Decimal
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import get_db
from app.main import app
from app.models import SyncChangeLog, SyncDeviceState
from app.sync_change_log import record_change, stamp_main_seq
from app.sync_device_auth import hash_token
from app.sync_pull_routes import register_sync_pull_routes

EMP = str(uuid.uuid4())
T0 = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
SECRET_OLD = "OLDVALUE-MUST-NOT-LEAVE"


def _paths(a):
    found = set()
    for route in a.router.routes:
        inner = getattr(route, "original_router", None)
        found |= {getattr(r, "path", None) for r in (inner.routes if inner is not None else [route])}
    return found


def test_off_by_default_and_registered_only_when_enabled():
    assert "/sync/pull" not in _paths(app)
    off = FastAPI()
    assert register_sync_pull_routes(off, enabled=False, main_device_id="main") is False
    assert "/sync/pull" not in _paths(off)
    on = FastAPI()
    assert register_sync_pull_routes(on, enabled=True, main_device_id="main") is True
    assert "/sync/pull" in _paths(on)


@pytest.fixture()
def env(monkeypatch):
    """Real PostgreSQL schema inside one outer transaction that is rolled back: the change log is append-only."""
    from app.db import engine
    conn = engine.connect()
    outer = conn.begin()
    factory = sessionmaker(bind=conn, autoflush=False, autocommit=False, join_transaction_mode="create_savepoint")
    tag = uuid.uuid4().hex[:6]
    factory.main_id, factory.asst, factory.fin = "main-" + tag, "asst-" + tag, "fin-" + tag
    with factory() as db:
        base = stamp_main_seq(db, [])
        db.add(SyncDeviceState(device_id=factory.asst, role="assistant_manager", credential_hash=hash_token("tok-a")))
        db.add(SyncDeviceState(device_id=factory.fin, role="finance", credential_hash=hash_token("tok-f")))
        db.commit()
    factory.base = base

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    before = len(app.router.routes)
    register_sync_pull_routes(app, enabled=True, main_device_id=factory.main_id)
    try:
        yield factory
    finally:
        del app.router.routes[before:]
        app.dependency_overrides.clear()
        outer.rollback()
        conn.close()


def A(env):
    return {"X-Sync-Device": env.asst, "Authorization": "Bearer tok-a"}


def F(env):
    return {"X-Sync-Device": env.fin, "Authorization": "Bearer tok-f"}


def add(db, device, field, old, new, entity="employees", uid=EMP):
    return record_change(db, device_id=device, entity=entity, uid=uid, field=field, old=old, new=new, local_time=T0)


def stamp_all(db, device):
    stamp_main_seq(db, db.query(SyncChangeLog).filter(SyncChangeLog.origin_device_id == device)
                   .order_by(SyncChangeLog.origin_counter).all())


def seed_main(env, stamp=True):
    with env() as db:
        add(db, env.main_id, "full_name", SECRET_OLD, "Ann")
        add(db, env.main_id, "basic_salary", None, Decimal("5000"))
        add(db, env.main_id, "status", "active", "inactive")
        if stamp:
            stamp_all(db, env.main_id)
        db.commit()


def test_requires_a_valid_device_token(env):
    with TestClient(app) as c:
        assert c.get("/sync/pull").status_code == 401
        assert c.get("/sync/pull", headers={"X-Sync-Device": env.fin, "Authorization": "Bearer bad"}).status_code == 401


def test_role_filtering_and_no_old_values(env):
    seed_main(env)
    with TestClient(app) as c:
        asst = c.get(f"/sync/pull?since={env.base}", headers=A(env)).json()
        fin_response = c.get(f"/sync/pull?since={env.base}", headers=F(env))
    fin = fin_response.json()
    assert {r["field"] for r in asst["rows"]} == {"full_name", "status"}      # salary is not visible to the assistant
    assert {r["field"] for r in fin["rows"]} == {"full_name", "basic_salary", "status"}
    assert SECRET_OLD not in fin_response.text and "old_value" not in fin_response.text
    assert asst["protocol_version"] == 1 and "main_epoch" in asst
    seqs = [r["main_seq"] for r in fin["rows"]]
    assert seqs == sorted(seqs)


def test_main_unnumbered_journal_rows_get_numbered_once(env):
    seed_main(env, stamp=False)
    b = env.base
    with TestClient(app) as c:
        first = c.get(f"/sync/pull?since={b}", headers=F(env)).json()
        again = c.get(f"/sync/pull?since={b}", headers=F(env)).json()
        later = c.get(f"/sync/pull?since={first['last_main_seq']}", headers=F(env)).json()
    assert [r["main_seq"] for r in first["rows"]] == [b + 1, b + 2, b + 3] and again["rows"] == first["rows"]
    assert later["rows"] == [] and later["last_main_seq"] == first["last_main_seq"] and later["has_more"] is False


def test_device_does_not_get_its_own_rows_back(env):
    b = env.base
    with env() as db:
        add(db, env.fin, "full_name", "A", "B")
        add(db, env.main_id, "status", "active", "inactive")
        stamp_all(db, env.fin)
        stamp_all(db, env.main_id)
        db.commit()
    with TestClient(app) as c:
        body = c.get(f"/sync/pull?since={b}", headers=F(env)).json()
    assert [r["field"] for r in body["rows"]] == ["status"]
    assert body["last_main_seq"] == b + 2          # moves past its own row too


def test_paging_delivers_each_row_once_in_order(env):
    b = env.base
    with env() as db:
        for i in range(5):
            add(db, env.main_id, "full_name", f"o{i}", f"n{i}")
        db.commit()
    seen, since = [], b
    with TestClient(app) as c:
        for _ in range(10):
            body = c.get(f"/sync/pull?since={since}&limit=2", headers=F(env)).json()
            seen += [r["main_seq"] for r in body["rows"]]
            since = body["last_main_seq"]
            if not body["has_more"]:
                break
    assert seen == [b + i for i in range(1, 6)]


def test_batch_of_only_hidden_rows_still_advances(env):
    b = env.base
    with env() as db:
        add(db, env.main_id, "basic_salary", None, Decimal("1"))
        add(db, env.main_id, "basic_salary", Decimal("1"), Decimal("2"))
        db.commit()
    with TestClient(app) as c:
        body = c.get(f"/sync/pull?since={b}", headers=A(env)).json()
    assert body["rows"] == [] and body["last_main_seq"] == b + 2


def test_since_ahead_of_main_is_refused_and_nothing_changes(env):
    seed_main(env)
    b = env.base
    with TestClient(app) as c:
        r = c.get(f"/sync/pull?since={b + 99}", headers=F(env))
        assert r.status_code == 409 and "rows" not in r.json()
        assert c.get(f"/sync/pull?since={b + 3}", headers=F(env)).status_code == 200   # equal is fine
    with env() as db:
        assert db.get(SyncDeviceState, env.fin).last_main_seq_acked == b + 3


@pytest.mark.parametrize("query", ["since=-1", "limit=0", "limit=1001", "since=x"])
def test_bad_parameters_are_422(env, query):
    with TestClient(app) as c:
        assert c.get("/sync/pull?" + query, headers=A(env)).status_code == 422


def test_revoked_device_is_refused(env):
    with env() as db:
        db.get(SyncDeviceState, env.fin).status = "revoked"
        db.commit()
    with TestClient(app) as c:
        assert c.get("/sync/pull", headers=F(env)).status_code == 401


def test_only_an_enabled_main_device_serves_other_devices():
    from types import SimpleNamespace
    from app.sync_pull_routes import serves_devices
    assert serves_devices(SimpleNamespace(sync_enabled=True, sync_device_role="main")) is True
    assert serves_devices(SimpleNamespace(sync_enabled=True, sync_device_role="secondary")) is False
    assert serves_devices(SimpleNamespace(sync_enabled=False, sync_device_role="main")) is False


def test_main_py_uses_serves_devices_for_pairing_pull_and_push():
    import inspect
    import app.main as m
    assert inspect.getsource(m).count("enabled=serves_devices(settings)") == 3


def _set_epoch(env, value):
    from app.models import SystemSetting
    from app.restore_lock import RESTORE_EPOCH_KEY
    with env() as db:
        row = db.get(SystemSetting, RESTORE_EPOCH_KEY)
        if row is None:
            db.add(SystemSetting(key=RESTORE_EPOCH_KEY, value=value, updated_by="test"))
        else:
            row.value = value
        db.commit()


def test_restore_epoch_mismatch_is_refused_and_a_matching_epoch_passes(env):
    seed_main(env)
    _set_epoch(env, "1764331200-ab12cd")
    with TestClient(app) as c:
        old = c.get("/sync/pull", headers=F(env))                                   # a device that never saw the epoch
        assert old.status_code == 409 and old.json() == {"detail": "epoch_mismatch"}
        wrong = c.get("/sync/pull?device_epoch=1764331100-aaaaaa", headers=F(env))  # an older epoch
        assert wrong.status_code == 409 and "rows" not in wrong.json()
        ok = c.get("/sync/pull?device_epoch=1764331200-ab12cd", headers=F(env))
        assert ok.status_code == 200 and ok.json()["main_epoch"] == "1764331200-ab12cd"
    with env() as db:
        assert db.get(SyncDeviceState, env.fin).last_main_seq_acked == 0            # a refused pull stamped nothing


def test_device_that_sends_an_epoch_to_a_main_that_never_restored_is_refused(env):
    with TestClient(app) as c:
        assert c.get("/sync/pull?device_epoch=1764331200-ab12cd", headers=F(env)).status_code == 409


def test_two_first_pulls_at_once_do_not_fail_on_the_numbering_lock():
    """Real committed data and two real sessions (the change log is append-only, so ids are random and rows stay)."""
    import threading
    from app.db import engine, SessionLocal
    from app.restore_lock import read_restore_epoch
    tag = uuid.uuid4().hex[:8]
    main_id, dev_a, dev_b = "m" + tag, "a" + tag, "b" + tag
    with SessionLocal() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("PostgreSQL only")
        for d in (dev_a, dev_b):
            db.add(SyncDeviceState(device_id=d, role="finance", credential_hash=hash_token("t-" + d)))
        for i in range(25):
            record_change(db, device_id=main_id, entity="departments", uid=str(uuid.uuid4()), field="name",
                          old=None, new="dep%d" % i, local_time=T0)
        db.commit()
        epoch = read_restore_epoch(db)
    a = FastAPI()
    register_sync_pull_routes(a, enabled=True, main_device_id=main_id)
    results, gate = {}, threading.Barrier(2)

    def go(dev):
        with TestClient(a, raise_server_exceptions=False) as c:
            gate.wait()
            qs = "" if epoch is None else "?device_epoch=" + epoch
            results[dev] = c.get("/sync/pull" + qs, headers={"X-Sync-Device": dev, "Authorization": "Bearer t-" + dev})

    threads = [threading.Thread(target=go, args=(d,)) for d in (dev_a, dev_b)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert {d: r.status_code for d, r in results.items()} == {dev_a: 200, dev_b: 200}
    assert [r["main_seq"] for r in results[dev_a].json()["rows"] if r["origin_device_id"] == main_id] == \
           [r["main_seq"] for r in results[dev_b].json()["rows"] if r["origin_device_id"] == main_id]
    with SessionLocal() as db:
        seqs = db.scalars(select(SyncChangeLog.main_seq).where(SyncChangeLog.origin_device_id == main_id)).all()
        assert len(seqs) == 25 and len(set(seqs)) == 25 and None not in seqs
        for d in (dev_a, dev_b):
            db.delete(db.get(SyncDeviceState, d))
        db.commit()


def test_national_id_and_fingerprint_id_sync_now_and_references_travel_only_as_uid(env):
    """Q3 (Mo, 29 Nov 2026): national id and fingerprint number sync to all devices."""
    from app.sync_change_log import SyncLogError
    with env() as db:
        for field in ("department_id", "id", "sync_uid", "national_uid", "branch_id"):
            with pytest.raises(SyncLogError):
                add(db, env.main_id, field, None, "x")
        assert add(db, env.main_id, "national_id", None, "29801010101011").field == "national_id"       # Q3: syncs
        assert add(db, env.main_id, "fingerprint_id", None, "F9").field == "fingerprint_id"             # Q3: syncs
        assert add(db, env.main_id, "passport_number", None, "P1").field == "passport_number"   # unchanged: still syncs
        assert add(db, env.main_id, "department_uid", None, str(uuid.uuid4())).field == "department_uid"


def test_hook_saves_an_employee_with_national_id_and_journals_it(env):   # Q3 (Mo, 29 Nov 2026)
    from datetime import date
    from app import sync_journal_hook as hook
    from app.models import Department, Employee
    hook.install(env, "hk-" + uuid.uuid4().hex[:6])
    try:
        with env() as db:
            dept = Department(name="d" + uuid.uuid4().hex[:6])
            db.add(dept)
            db.flush()
            emp = Employee(code="X" + uuid.uuid4().hex[:6], full_name="N", department_id=dept.id, position="p",
                           hire_date=date(2024, 1, 1), basic_salary=Decimal("1"), daily_hours=Decimal("8"),
                           national_id="29801010101011", fingerprint_id="F1")
            db.add(emp)
            db.commit()
            emp_uid = emp.sync_uid
            emp.national_id = "29801010101012"
            db.commit()
            fields = {r.field for r in db.query(SyncChangeLog).filter(SyncChangeLog.uid == emp_uid)}
            assert "full_name" in fields and {"national_id", "fingerprint_id"} <= fields   # Q3: journaled
    finally:
        hook.uninstall(env)


def test_batch_made_only_of_the_devices_own_rows_still_advances(env):
    b = env.base
    with env() as db:
        add(db, env.fin, "full_name", None, "mine")
        add(db, env.fin, "status", None, "active")
        stamp_all(db, env.fin)
        db.commit()
    with TestClient(app) as c:
        body = c.get(f"/sync/pull?since={b}", headers=F(env)).json()
    assert body["rows"] == [] and body["last_main_seq"] == b + 2 and body["has_more"] is False
