"""Names-only record of a push refused after a restore (as relayed by the lead). Migration 0098."""
from decimal import Decimal

import pytest
from sqlalchemy import func, inspect as sa_inspect, select, text

from app.models import AuditLog, Employee, SyncChangeLog, SyncRefusedPush, SyncRefusedPushRow, SystemSetting
from app.sync_refused_pushes import mark_reviewed, open_refused_pushes, record_refused_push
from tests.test_sync_stage4_push import Dev, env, push  # noqa: F401

SECRET = "SECRETNAME-Zq9"


@pytest.fixture(autouse=True)
def _clean_refusal_records():
    """Each case starts from an empty refusal log.

    The cases in this file read the record table as a whole (`count(SyncRefusedPush.id)`), so a row left by another
    case makes the next one pass or fail for the wrong reason. Cleaning before every case is what keeps a failure here
    a statement about the code (Main, 10 Dec 2026).
    """
    from app.db import engine
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM sync_refused_push_rows"))
        conn.execute(text("DELETE FROM sync_refused_pushes"))
        conn.execute(text("DELETE FROM audit_logs WHERE action = 'sync_push_refused_after_restore'"))
    yield
MAIN_EPOCH = "1764331200-ab12cd"


def _rows(env):
    d = Dev(env.fin)
    return [d.row("set", "employees", env.emp_uid, "full_name", "Ann", SECRET),
            d.row("set", "employees", env.emp_uid, "nationality", "egyptian", "martian-Q7")]


def _set_epoch(env):
    with env.factory() as db:
        db.add(SystemSetting(key="restore_epoch", value=MAIN_EPOCH, updated_by="t"))
        db.commit()


CASES = [
    ("epoch_mismatch", dict(device_epoch="1764331200-ffffff"), True),
    ("device_epoch_older_decision_needed", dict(device_epoch="1700000000-aaaaaa"), True),
    ("device_epoch_newer", dict(device_epoch="1764331300-aaaaaa"), True),
    ("device_counter_ahead", dict(device_last_synced_counter=50), False),
]


def _fire(env, reason, over, with_main_epoch):
    if with_main_epoch:
        _set_epoch(env)
    r = push(env, env.fin, _rows(env), **over)
    assert r.status_code == 409 and r.json()["reason"] == reason, r.text
    return r


@pytest.mark.parametrize("reason,over,with_main_epoch", CASES, ids=[c[0] for c in CASES])
def test_each_restore_refusal_writes_one_header_and_names_only_lines(env, reason, over, with_main_epoch):
    _fire(env, reason, over, with_main_epoch)
    with env.factory() as db:
        heads = db.scalars(select(SyncRefusedPush).where(SyncRefusedPush.device_id == env.fin)).all()
        assert len(heads) == 1
        h = heads[0]
        assert (h.reason, h.role, h.status, h.row_count, h.max_origin_counter) == (reason, "finance", "open", 2, 2)
        assert h.device_epoch == (over.get("device_epoch") or "") and h.main_epoch == (MAIN_EPOCH if with_main_epoch else "")
        lines = db.scalars(select(SyncRefusedPushRow).where(SyncRefusedPushRow.push_id == h.id)
                           .order_by(SyncRefusedPushRow.origin_counter)).all()
        assert [(x.origin_counter, x.entity, x.uid, x.field, x.op) for x in lines] == [
            (1, "employees", env.emp_uid, "full_name", "set"), (2, "employees", env.emp_uid, "nationality", "set")]
        a = db.scalars(select(AuditLog).where(AuditLog.action == "sync_push_refused_after_restore",
                                              AuditLog.entity_id == env.fin)).all()
        assert [(x.actor, x.new_value) for x in a] == [("device:" + env.fin, f"{reason}; rows=2")]


def test_no_value_is_stored_anywhere_and_main_data_is_unchanged(env):
    _fire(env, *CASES[1][0:1], CASES[1][1], True)
    with env.factory() as db:
        for table in ("sync_refused_pushes", "sync_refused_push_rows"):
            cols = [c["name"] for c in sa_inspect(db.get_bind()).get_columns(table)]
            assert not {"value", "old_value", "new_value", "values"} & set(cols)
            blob = " ".join(str(v) for row in db.execute(text(f"SELECT * FROM {table}")).all() for v in row)
            assert SECRET not in blob and "martian-Q7" not in blob and "egyptian" not in blob
        blob = " ".join(str(v) for r in db.scalars(select(AuditLog).where(AuditLog.entity_id == env.fin)).all()
                        for v in (r.old_value, r.new_value, r.reason))
        assert SECRET not in blob and "martian-Q7" not in blob
        emp = db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid))
        assert emp.full_name == "Ann" and emp.nationality != "martian-Q7"
        assert db.scalar(select(func.count(SyncChangeLog.id)).where(SyncChangeLog.origin_device_id == env.fin)) == 0


def test_a_retry_of_the_same_push_adds_no_second_record_and_a_new_epoch_adds_one(env):
    _set_epoch(env)
    for _ in range(3):
        push(env, env.fin, _rows(env), device_epoch="1700000000-aaaaaa")
    push(env, env.fin, _rows(env), device_epoch="1600000000-bbbbbb")
    with env.factory() as db:
        assert db.scalar(select(func.count(SyncRefusedPush.id)).where(SyncRefusedPush.device_id == env.fin)) == 2
        assert db.scalar(select(func.count(SyncRefusedPushRow.id))) >= 4
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "sync_push_refused_after_restore",
                                                               AuditLog.entity_id == env.fin)) == 2


def test_other_refusals_write_no_record(env):
    """A row-level refusal (422) names the row and the counter back to the device, so the device can fix it: those are
    not the stopped-device case and still write no record. The session refusals that leave a device stuck are the ones
    recorded, whatever their reason (see test_a_refused_session_for_any_reason_is_recorded)."""
    d = Dev(env.asst)
    bad = [d.row("set", "employees", env.emp_uid, "basic_salary", Decimal("1"), Decimal("2"))]
    r = push(env, env.asst, bad)
    assert r.status_code == 422                               # role refusal, not a restore
    with env.factory() as db:
        assert db.scalar(select(func.count(SyncRefusedPush.id))) == 0
    # A session the protocol refuses is the stopped-device case: it is recorded now, with the reason it named.
    r = push(env, env.fin, _rows(env), protocol_version=99)
    assert r.status_code in (409, 422)
    with env.factory() as db:
        recorded = db.scalars(select(SyncRefusedPush.reason)).all()
        assert len(recorded) == 1 and recorded[0] not in (
            "device_epoch_newer", "device_counter_ahead", "device_epoch_older_decision_needed", "epoch_mismatch")


def test_a_failing_insert_still_returns_the_refusal(env, monkeypatch):
    import app.sync_refused_pushes as m
    monkeypatch.setattr(m, "SyncRefusedPushRow", None)        # calling None raises TypeError inside the record function
    _set_epoch(env)
    r = push(env, env.fin, _rows(env), device_epoch="1700000000-aaaaaa")
    assert r.status_code == 409 and r.json()["reason"] == "device_epoch_older_decision_needed"


def test_admin_list_and_mark_reviewed_change_only_status_reviewer_and_time(env):
    _fire(env, *CASES[0][0:1], CASES[0][1], True)
    with env.factory() as db:
        listed = open_refused_pushes(db)
        mine = [(h, rows) for h, rows in listed if h.device_id == env.fin]
        assert len(mine) == 1 and len(mine[0][1]) == 2
        h = mine[0][0]
        before = (h.device_id, h.role, h.reason, h.row_count, h.device_epoch)
        for bad in ("", "  ", None):
            with pytest.raises(ValueError):
                mark_reviewed(db, push_id=h.id, reviewed_by=bad)
        with pytest.raises(ValueError):
            mark_reviewed(db, push_id=h.id + 10 ** 9, reviewed_by="admin")
        done = mark_reviewed(db, push_id=h.id, reviewed_by=" admin ")
        assert (done.status, done.reviewed_by) == ("reviewed", "admin") and done.reviewed_at is not None
        assert (done.device_id, done.role, done.reason, done.row_count, done.device_epoch) == before
        with pytest.raises(ValueError):
            mark_reviewed(db, push_id=h.id, reviewed_by="admin")
        assert [x for x, _ in open_refused_pushes(db) if x.device_id == env.fin] == []
        db.rollback()


def test_record_function_takes_any_reason_and_ignores_a_row_without_a_counter(env):
    """Main, 10 Dec 2026: the reason is no longer filtered. A row the record cannot name (no origin_counter) still
    writes nothing, and neither does a blank reason."""
    with env.factory() as db:
        assert record_refused_push(db, device_id=env.fin, role="finance", reason="body_not_acceptable",
                                   device_epoch=None, main_epoch=None, rows=[]) is not None
        assert record_refused_push(db, device_id=env.fin, role="finance", reason="device_epoch_newer",
                                   device_epoch="1", main_epoch=None, rows=[{"origin_counter": 1}]) is None
        assert record_refused_push(db, device_id=env.fin, role="finance", reason="   ", device_epoch="",
                                   main_epoch="", rows=[]) is None
        reasons = db.scalars(select(SyncRefusedPush.reason).where(SyncRefusedPush.device_id == env.fin)).all()
        assert reasons == ["body_not_acceptable"]


def test_migration_0098_tables_constraints_and_no_value_column():
    from app.db import engine
    insp = sa_inspect(engine)
    assert {"sync_refused_pushes", "sync_refused_push_rows"} <= set(insp.get_table_names())
    assert any(c["column_names"] == ["device_id", "reason", "device_epoch", "max_origin_counter"]
               for c in insp.get_unique_constraints("sync_refused_pushes"))
    assert any(fk["referred_table"] == "sync_refused_pushes" and fk["options"].get("ondelete") == "CASCADE"
               for fk in insp.get_foreign_keys("sync_refused_push_rows"))


def test_retry_returns_the_same_record_and_the_role_is_the_devices_role(env):
    with env.factory() as db:
        db.add(SystemSetting(key="restore_epoch", value=MAIN_EPOCH, updated_by="t"))
        db.commit()
    d = Dev(env.asst)
    rows = [d.row("set", "employees", env.emp_uid, "nationality", "egyptian", "martian-Q7")]
    kw = dict(device_id=env.asst, role="assistant_manager", reason="device_epoch_older_decision_needed",
              device_epoch="1700000000-aaaaaa", main_epoch=MAIN_EPOCH, rows=rows)
    with env.factory() as db:
        first = record_refused_push(db, **kw)
        again = record_refused_push(db, **kw)
        assert first is not None and again == first
        assert db.get(SyncRefusedPush, first).role == "assistant_manager"
        # Any reason is recorded now, and a retry of the same reason returns the same record rather than a second one.
        other = record_refused_push(db, **{**kw, "reason": "not_a_restore_reason"})
        assert other is not None and other != first
        assert record_refused_push(db, **{**kw, "reason": "not_a_restore_reason"}) == other
        db.rollback()


def test_a_duplicate_key_race_on_the_record_still_returns_the_same_refusal(env, monkeypatch):
    """Two refused pushes racing: both pass the 'already recorded?' read, the second insert hits the unique key
    (IntegrityError). The refusal must still be the same 409 and no second record exists."""
    import app.sync_refused_pushes as m
    from sqlalchemy import false, select as real_select
    over = dict(device_epoch="1700000000-aaaaaa")
    _set_epoch(env)
    first = push(env, env.fin, _rows(env), **over)
    assert first.status_code == 409
    monkeypatch.setattr(m, "select", lambda *a, **k: real_select(SyncRefusedPush.id).where(false()))   # the read sees nothing
    second = push(env, env.fin, _rows(env), **over)
    assert second.status_code == 409 and second.json() == first.json()
    with env.factory() as db:
        assert db.scalar(select(func.count(SyncRefusedPush.id)).where(SyncRefusedPush.device_id == env.fin)) == 1


def test_the_longest_field_name_a_push_may_carry_is_recorded_whole(env):
    from app.sync_push_routes import PushRow
    width = PushRow.model_fields["field"].metadata[0].max_length
    longest = "f" * width
    rows = [dict(origin_counter=1, entity="employees", uid=env.emp_uid, field=longest, op="set")]
    with env.factory() as db:
        rid = record_refused_push(db, device_id=env.fin, role="finance", reason="device_epoch_newer", device_epoch="1764331300-aaaaaa",
                                  main_epoch="1764331200-ab12cd", rows=rows)
        assert rid is not None
        assert db.scalar(select(SyncRefusedPushRow.field).where(SyncRefusedPushRow.push_id == rid)) == longest
    for entity, uid, op in (("e" * PushRow.model_fields["entity"].metadata[0].max_length, "u" * 36, "delete"),):
        with env.factory() as db:
            rows = [dict(origin_counter=2, entity=entity, uid=uid, field="x", op=op)]
            assert record_refused_push(db, device_id=env.fin, role="finance", reason="device_counter_ahead", device_epoch="",
                                       main_epoch="", rows=rows) is not None


def test_a_later_refused_push_with_higher_counters_or_another_reason_is_a_new_record(env):
    _set_epoch(env)
    d = Dev(env.fin)
    first = [d.row("set", "employees", env.emp_uid, "full_name", "a", "A1"), d.row("set", "employees", env.emp_uid, "full_name", "a", "A2")]
    assert push(env, env.fin, first, device_epoch="1764331200-ffffff").json()["reason"] == "epoch_mismatch"
    later = first + [d.row("set", "employees", env.emp_uid, "full_name", "a", "A3"), d.row("set", "employees", env.emp_uid, "full_name", "a", "A4")]
    assert push(env, env.fin, later, device_epoch="1764331200-ffffff").json()["reason"] == "epoch_mismatch"
    with env.factory() as db:
        tops = sorted(db.scalars(select(SyncRefusedPush.max_origin_counter).where(SyncRefusedPush.device_id == env.fin)).all())
        assert tops == [2, 4]
        # same device, same device epoch, same top counter, other reason (main restored again): a new record
        db.execute(text("update system_settings set value='1800000000-aaaaaa' where key='restore_epoch'"))
        db.commit()
    assert push(env, env.fin, later, device_epoch="1764331200-ffffff").json()["reason"] == "device_epoch_older_decision_needed"
    with env.factory() as db:
        got = sorted(db.execute(select(SyncRefusedPush.reason, SyncRefusedPush.max_origin_counter).where(SyncRefusedPush.device_id == env.fin)).all())
        assert got == [("device_epoch_older_decision_needed", 4), ("epoch_mismatch", 2), ("epoch_mismatch", 4)]


def test_any_exception_in_the_record_function_still_returns_the_refusal(env, monkeypatch):
    import app.sync_refused_pushes as m

    def boom(*a, **k):
        raise RuntimeError("logging fault")
    monkeypatch.setattr(m, "select", boom)
    _set_epoch(env)
    r = push(env, env.fin, _rows(env), device_epoch="1700000000-aaaaaa")
    assert r.status_code == 409 and r.json()["reason"] == "device_epoch_older_decision_needed"


def test_a_refused_session_for_any_reason_is_recorded(env):
    """Main, 10 Dec 2026: a session the device cannot push is recorded whatever the reason names, so the administrator
    sees the stopped device instead of an empty screen."""
    from app.sync_refused_pushes import record_refused_push
    d = Dev(env.fin)
    rows = [d.row("set", "employees", env.emp_uid, "full_name", "Ann", SECRET)]
    with env.factory() as db:
        push_id = record_refused_push(db, device_id=env.fin, role="finance", reason="incomplete_record",
                                      device_epoch="", main_epoch="", rows=rows)
    assert push_id is not None
    with env.factory() as db:
        heads = db.scalars(select(SyncRefusedPush).where(SyncRefusedPush.device_id == env.fin)).all()
        assert [h.reason for h in heads] == ["incomplete_record"]
        assert [(h.row_count, h.status) for h in heads] == [(1, "open")]
        assert [head.reason for head, _ in open_refused_pushes(db)] == ["incomplete_record"]


def test_a_record_the_database_refuses_is_named_in_the_log(env, monkeypatch, caplog):
    """The reason is written whatever it says, so the failure that used to be swallowed silently now names the device
    and the reason in the log: the refusal still comes back as the refusal, but it is not invisible."""
    import logging
    import app.sync_refused_pushes as m
    monkeypatch.setattr(m, "SyncRefusedPushRow", None)     # calling None raises inside the record function
    d = Dev(env.fin)
    rows = [d.row("set", "employees", env.emp_uid, "full_name", "Ann", SECRET)]
    with caplog.at_level(logging.ERROR, logger="app.sync_refused_pushes"):
        with env.factory() as db:
            assert record_refused_push(db, device_id=env.fin, role="finance", reason="repair_required",
                                       device_epoch="", main_epoch="", rows=rows) is None
    lines = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert any(env.fin in line and "repair_required" in line for line in lines), lines
