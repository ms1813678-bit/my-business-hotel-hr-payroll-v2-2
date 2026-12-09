"""Full snapshot at first pairing: a device that has never pulled receives the rows that existed before sync.

The journal only holds changes made after sync was switched on, so an employee typed before that had no rows at all.
These tests build such rows directly (no journal rows) and ask the real pull route for them.
"""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db import get_db
from app.main import app
from app.models import Department, Employee, SyncChangeLog, SyncDeviceState
from app.sync_baseline import ensure_baseline
from app.sync_change_log import record_change, stamp_main_seq, value_of
from app.sync_device_auth import hash_token
from app.sync_pull_routes import register_sync_pull_routes

T0 = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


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


def pre_sync_employee(env, *, code="E-1", name="Ann"):
    """An employee and its department as they exist on a hotel laptop that has been in use for a year: no journal rows."""
    with env() as db:
        dep = Department(name="Front Office", name_en="Front Office", name_zh="前厅")
        db.add(dep)
        db.flush()
        emp = Employee(code=code, full_name=name, department_id=dep.id, hire_date=date(2025, 1, 5),
                       position="Receptionist", basic_salary=Decimal("6000"), daily_hours=Decimal("8"), status="active")
        db.add(emp)
        db.commit()
        return dep.sync_uid, emp.sync_uid


def test_an_employee_typed_before_sync_reaches_a_device_that_has_never_pulled(env):
    dep_uid, emp_uid = pre_sync_employee(env)
    with TestClient(app) as c:
        body = c.get("/sync/pull?since=0", headers=F(env)).json()
    rows = {(r["entity"], r["uid"], r["field"]) for r in body["rows"]}
    assert ("employees", emp_uid, "full_name") in rows
    assert ("employees", emp_uid, "code") in rows
    assert ("employees", emp_uid, "hire_date") in rows
    assert ("employees", emp_uid, "department_uid") in rows
    assert ("departments", dep_uid, "name_en") in rows
    by_key = {(r["entity"], r["uid"], r["field"]): r["value"] for r in body["rows"]}
    parent = value_of(by_key[("employees", emp_uid, "department_uid")], "employees", emp_uid, "department_uid")
    assert parent == dep_uid      # the parent travels as a uid, never an integer id


def test_the_baseline_is_written_once(env):
    dep_uid, emp_uid = pre_sync_employee(env)
    with TestClient(app) as c:
        first = c.get("/sync/pull?since=0", headers=F(env)).json()
        with env() as db:
            rows_after_first = db.scalar(select(func.count()).select_from(SyncChangeLog))
        again = c.get("/sync/pull?since=0", headers=F(env)).json()
        with env() as db:
            rows_after_second = db.scalar(select(func.count()).select_from(SyncChangeLog))
    # since=0 always returns the whole journal; what must not grow is the journal itself
    assert rows_after_second == rows_after_first
    assert again["rows"] == first["rows"]
    assert ("employees", emp_uid, "full_name") in {(r["entity"], r["uid"], r["field"]) for r in first["rows"]}


def test_a_field_that_already_has_a_journal_row_is_not_written_again(env):
    dep_uid, emp_uid = pre_sync_employee(env)
    with env() as db:
        record_change(db, device_id=env.main_id, entity="employees", uid=emp_uid, field="full_name",
                      old="Ann", new="Ann", local_time=T0)
        db.commit()
        counts = ensure_baseline(db, device_id=env.main_id)
        db.commit()
    assert counts["written"] > 0
    with env() as db:
        names = db.scalars(select(SyncChangeLog).where(SyncChangeLog.entity == "employees",
                                                       SyncChangeLog.uid == emp_uid,
                                                       SyncChangeLog.field == "full_name")).all()
    assert len(names) == 1               # the field that was already journaled keeps its single row


def test_the_role_filter_still_hides_the_salary_from_the_assistant(env):
    dep_uid, emp_uid = pre_sync_employee(env)
    with TestClient(app) as c:
        asst = c.get("/sync/pull?since=0", headers=A(env)).json()
        fin = c.get("/sync/pull?since=0", headers=F(env)).json()
    asst_fields = {r["field"] for r in asst["rows"] if r["entity"] == "employees"}
    fin_fields = {r["field"] for r in fin["rows"] if r["entity"] == "employees"}
    assert "basic_salary" not in asst_fields
    assert "basic_salary" in fin_fields
    assert "full_name" in asst_fields
