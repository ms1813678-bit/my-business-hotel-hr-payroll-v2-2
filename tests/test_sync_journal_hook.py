"""Stage 2 change-log hook: off means nothing runs; on journals field edits of the four synced tables.

Every test runs inside an outer transaction that is rolled back at the end, so no business row and no
(append-only) log row survives. session.commit() inside a test only releases a savepoint, but the
before_commit hook still fires, which is what is under test.
"""
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker

from app import sync_journal_hook as hook
from app.db import SessionLocal, engine
from app.models import Department, Employee, LeaveRecord, LeaveType, SyncChangeLog
from app.sync_change_log import verify_chain

DEV = "dev-test"


def _factory(conn):
    return sessionmaker(bind=conn, autoflush=False, autocommit=False, join_transaction_mode="create_savepoint")


@pytest.fixture()
def conn():
    c = engine.connect()
    outer = c.begin()
    yield c
    outer.rollback()
    c.close()


@pytest.fixture()
def on(conn):
    f = _factory(conn)
    hook.install(f, DEV)
    yield f
    hook.uninstall(f)


def rows(db, dev=DEV):
    return db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == dev)
                      .order_by(SyncChangeLog.origin_counter)).all()


def summary(db):
    return [(r.op, r.entity, r.field) for r in rows(db)]


def mk_dept(db, name=None):
    d = Department(name=name or "d" + uuid.uuid4().hex[:10])
    db.add(d)
    db.commit()
    return d


def mk_emp(db, dept):
    e = Employee(code="E" + uuid.uuid4().hex[:10], full_name="Ann", department_id=dept.id, position="p",
                 hire_date=date(2024, 1, 1), basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
    db.add(e)
    db.commit()
    return e


def mk_type(db):
    t = LeaveType(code="t" + uuid.uuid4().hex[:10], name_ar="ا", name_en="x")
    db.add(t)
    db.commit()
    return t


def mk_leave(db, e, t):
    r = LeaveRecord(employee_id=e.id, leave_type_id=t.id, start_date=date(2026, 3, 1), end_date=date(2026, 3, 2),
                    calendar_days=2, charged_days=Decimal("2"), reason="r", created_by="u")
    db.add(r)
    db.commit()
    return r


# ---------- off ----------

def test_off_registers_nothing_and_logs_nothing(conn):
    f = _factory(conn)
    assert hook.install_if_enabled(SimpleNamespace(sync_enabled=False, sync_device_id=DEV), f) is False
    assert not event.contains(f, "after_flush", hook._after_flush)
    assert not event.contains(f, "after_soft_rollback", hook._after_soft_rollback)
    assert not hook.is_installed(f)
    with f() as db:
        e = mk_emp(db, mk_dept(db))
        e.full_name = "Bob"
        db.commit()
        assert rows(db) == []
        assert db.scalar(select(SyncChangeLog.id).where(SyncChangeLog.uid == e.sync_uid)) is None


def test_default_setting_is_off():
    from app.config import settings
    assert settings.sync_enabled is False
    assert settings.sync_device_id == "main"
    assert not hook.is_installed(SessionLocal)


def test_on_registers_and_uninstall_removes(conn):
    f = _factory(conn)
    assert hook.install_if_enabled(SimpleNamespace(sync_enabled=True, sync_device_id=DEV), f) is True
    assert hook.is_installed(f) and event.contains(f, "after_flush", hook._after_flush)
    hook.install(f, DEV)  # twice is safe
    hook.uninstall(f)
    assert not hook.is_installed(f) and not event.contains(f, "after_flush", hook._after_flush)


# ---------- on ----------

def test_department_create_edit_delete(on):
    with on() as db:
        d = mk_dept(db, "Front")
        got = summary(db)
        assert got[0] == ("create", "departments", "*")
        assert sorted(got[1:]) == [("set", "departments", "active"), ("set", "departments", "name")]
        before = len(rows(db))
        d.name = "Front2"
        db.commit()
        new = rows(db)[before:]
        assert [(r.field, r.op) for r in new] == [("name", "set")]
        db.delete(d)
        db.commit()
        assert rows(db)[-1].op == "delete" and rows(db)[-1].uid == d.sync_uid


def test_employee_edit_maps_department_fk_to_uid_and_skips_branch(on):
    with on() as db:
        d1, d2 = mk_dept(db), mk_dept(db)
        e = mk_emp(db, d1)
        n = len(rows(db))
        e.department_id = d2.id
        e.branch_id = None
        e.position = "boss"
        db.commit()
        new = {r.field: r for r in rows(db)[n:]}
        assert set(new) == {"department_uid", "position"}
        assert d2.sync_uid in new["department_uid"].new_value and d1.sync_uid in new["department_uid"].old_value
        assert not any(r.field.endswith("_id") for r in rows(db))


def test_employee_create_journals_uid_ref_and_no_branch(on):
    with on() as db:
        d = mk_dept(db)
        e = mk_emp(db, d)
        mine = [r for r in rows(db) if r.uid == e.sync_uid]
        fields = {r.field for r in mine}
        assert mine[0].op == "create"
        assert {"code", "full_name", "department_uid", "position", "hire_date", "basic_salary"} <= fields
        assert "branch_id" not in fields and "photo_path" not in fields and "id" not in fields


def test_leave_type_and_leave_record(on):
    with on() as db:
        e = mk_emp(db, mk_dept(db))
        t = mk_type(db)
        r = mk_leave(db, e, t)
        mine = {x.field for x in rows(db) if x.uid == r.sync_uid}
        assert {"employee_uid", "leave_type_uid", "start_date", "charged_days", "status"} <= mine
        n = len(rows(db))
        r.status = "confirmed"
        t.name_en = "y"
        db.commit()
        assert sorted((x.entity, x.field) for x in rows(db)[n:]) == [("leave_records", "status"), ("leave_types", "name_en")]


def test_unchanged_row_and_noop_assignment_journal_nothing(on):
    with on() as db:
        d = mk_dept(db)
        n = len(rows(db))
        d.name = d.name
        db.commit()
        assert len(rows(db)) == n


def test_other_tables_not_journaled(on):
    from app.models import Branch
    with on() as db:
        dept_id = mk_dept(db).id
        n = len(rows(db))
        db.add(Branch(name="b" + uuid.uuid4().hex[:8], department_id=dept_id))
        db.commit()
        assert len(rows(db)) == n


def test_rollback_leaves_no_log_rows(on):
    with on() as db:
        d = mk_dept(db)
        n = len(rows(db))
        d.name = "zzz"
        db.flush()
        db.rollback()
        db.commit()
        assert len(rows(db)) == n
        assert db.info.get(hook._QUEUE_KEY) == []


def test_rolled_back_savepoint_drops_only_its_own_entries(on):
    with on() as db:
        d = mk_dept(db)
        n = len(rows(db))
        d.name = "kept"
        db.flush()
        sp = db.begin_nested()
        d.name = "dropped"
        db.flush()
        sp.rollback()
        db.commit()
        new = rows(db)[n:]
        assert len(new) == 1 and "kept" in new[0].new_value


def test_counters_chain_and_restore_epoch(on):
    from app.models import SystemSetting
    with on() as db:
        db.add(SystemSetting(key="restore_epoch", value="1700000000-abc", updated_by="test"))
        db.commit()
        d = mk_dept(db)
        d.name = "x" + uuid.uuid4().hex[:6]
        db.commit()
        rs = rows(db)
        assert [r.origin_counter for r in rs] == list(range(1, len(rs) + 1))
        assert all(r.restore_epoch == "1700000000-abc" for r in rs)
        verify_chain(db, DEV)


def test_journal_failure_blocks_the_save(on, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("journal down")
    monkeypatch.setattr(hook, "record_change", boom)
    with on() as db:
        db.add(Department(name="d" + uuid.uuid4().hex[:8]))
        with pytest.raises(RuntimeError):
            db.commit()
