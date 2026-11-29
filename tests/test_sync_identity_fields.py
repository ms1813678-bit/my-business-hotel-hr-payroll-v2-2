"""Q3 (relayed 29 Nov, option 3): national_id and fingerprint_id sync to every role. Pull, back-fill, no-leak."""
import logging
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, Department, Employee, SyncChangeLog
from app.sync_backfill import journal_existing_identity_values
from app.sync_change_log import stamp_main_seq, value_of
from tests.test_sync_stage4_pull import A, F, env  # noqa: F401
from app import sync_journal_hook as hook

NID, FID = "29801010101011", "FP-7731"


def _employee(db, tag, nid=NID, fid=FID):
    dept = Department(name="d" + tag)
    db.add(dept)
    db.flush()
    emp = Employee(code="X" + tag, full_name="N" + tag, department_id=dept.id, position="p", hire_date=date(2024, 1, 1),
                   basic_salary=Decimal("1"), daily_hours=Decimal("8"), national_id=nid, fingerprint_id=fid)
    db.add(emp)
    db.flush()
    return emp


def test_backfill_writes_each_non_empty_value_once_and_only_once(env):
    b = env.base
    with env() as db:
        e1 = _employee(db, "a1")
        e2 = _employee(db, "a2", nid="", fid=None)
        e3 = _employee(db, "a3", nid="  ", fid="F3")
        u1, u2, u3 = e1.sync_uid, e2.sync_uid, e3.sync_uid
        n = journal_existing_identity_values(db, main_device_id=env.main_id)
        again = journal_existing_identity_values(db, main_device_id=env.main_id)
        db.commit()
        assert again == 0
        rows = db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.main_id,
                                                      SyncChangeLog.entity == "employees",
                                                      SyncChangeLog.uid.in_([u1, u2, u3]))).all()
        got = sorted((r.uid == u1, r.uid == u3, r.field) for r in rows)
        assert n == len(rows) >= 3
        assert (True, False, "national_id") in got and (True, False, "fingerprint_id") in got
        assert (False, True, "fingerprint_id") in got and not any(r.uid == u2 for r in rows) and \
            not any(r.uid == u3 and r.field == "national_id" for r in rows)


def test_all_three_roles_receive_both_ids_and_never_an_old_value(env):
    b = env.base
    with env() as db:
        emp = _employee(db, "b1")
        uid = emp.sync_uid
        journal_existing_identity_values(db, main_device_id=env.main_id)
        db.commit()
    with TestClient(app) as c:
        for headers in (A(env), F(env)):
            body = c.get(f"/sync/pull?since={b}&limit=1000", headers=headers).json()
            mine = {r["field"]: r["value"] for r in body["rows"] if r["uid"] == uid}
            assert {"national_id", "fingerprint_id"} <= set(mine)
            assert value_of(mine["national_id"], "employees", uid, "national_id") == NID
            assert all("old_value" not in r for r in body["rows"])


def test_a_later_change_is_journaled_by_the_hook_and_reaches_the_assistant(env):
    hook.install(env, env.main_id)
    try:
        b = env.base
        with env() as db:
            emp = _employee(db, "c1", nid=None, fid=None)
            db.commit()
            uid = emp.sync_uid
            emp.national_id = "30001010101010"
            db.commit()
        with TestClient(app) as c:
            body = c.get(f"/sync/pull?since={b}&limit=1000", headers=A(env)).json()
        assert any(r["uid"] == uid and r["field"] == "national_id" for r in body["rows"])
    finally:
        hook.uninstall(env)


def test_no_log_line_or_audit_row_carries_an_id_value(env, caplog):
    b = env.base
    with env() as db:
        emp = _employee(db, "d1")
        journal_existing_identity_values(db, main_device_id=env.main_id)
        db.commit()
    with caplog.at_level(logging.DEBUG):
        with TestClient(app) as c:
            for headers in (A(env), F(env)):
                c.get(f"/sync/pull?since={b}&limit=1000", headers=headers)
                c.get(f"/sync/pull?since={b + 10 ** 6}", headers=headers)       # a refused pull
    assert NID not in caplog.text and FID not in caplog.text
    with env() as db:
        blob = " ".join(str(v) for r in db.scalars(select(AuditLog)).all() for v in (r.old_value, r.new_value, r.reason))
        assert NID not in blob and FID not in blob
