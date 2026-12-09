"""Sync executor on PostgreSQL: one session, one transaction, rolled back after every test.

Every test uses its own random device ids. Nothing is committed, so a rerun in the same database passes.
apply_op is a recording stand-in: the executor does not invent business writes.
"""
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import SyncChangeLog, SyncConflict, SyncDeviceState, SyncReturnedSession
from app.sync_change_log import ChainBroken, SyncLogError, _encode, import_consumed
from app.sync_executor import APPLIED, BLOCKED, REFUSED, RETURNED_SESSION, apply_session
from tests.test_sync_apply import mk

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
EMP = str(uuid.uuid4())
OTHER = str(uuid.uuid4())


@pytest.fixture()
def db():
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


@pytest.fixture()
def dev():
    return "dev-" + uuid.uuid4().hex[:12]


def add_device(db, dev, role="finance", status="active"):
    db.add(SyncDeviceState(device_id=dev, role=role, status=status))
    db.flush()


def run(db, dev, rows, **over):
    seen = over.pop("seen", [])
    held = {r.origin_counter: r.row_hash for r in db.scalars(
        select(SyncChangeLog).where(SyncChangeLog.origin_device_id == dev))}
    kw = dict(device_id=dev, role="finance", rows=rows, applied=held, main_values={},
              main_deleted=set(), main_touched=set(), may_edit=lambda *a: True,
              apply_op=lambda d, op: seen.append((op.entity, op.uid, op.origin_counter)),
              main_epoch=3, device_epoch=3, device_last_synced_counter=0, protocol_version=1, now=T0)
    kw.update(over)
    return apply_session(db, **kw)


def log_rows(db, dev):
    return db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == dev)
                      .order_by(SyncChangeLog.origin_counter)).all()


def test_applied_session_imports_rows_with_original_counters_and_stamps_main_seq(db, dev):
    add_device(db, dev)
    rows = mk([("set", "employees", EMP, "full_name", "A", "B"), ("set", "employees", EMP, "full_name", "B", "C")],
              device=dev)
    seen = []
    out = run(db, dev, rows, main_values={("employees", EMP, "full_name"): "A"}, seen=seen)
    assert (out.outcome, out.last_counter) == (APPLIED, 2) and [s[2] for s in seen] == [1, 2]
    logged = log_rows(db, dev)
    assert [r.origin_counter for r in logged] == [1, 2]
    assert [r.row_hash for r in logged] == [r["row_hash"] for r in rows]  # original hashes, not new ones
    assert all(r.main_seq is not None for r in logged)
    assert db.get(SyncDeviceState, dev).last_counter_received == 2


def test_replay_of_the_same_session_adds_nothing(db, dev):
    add_device(db, dev)
    rows = mk([("set", "employees", EMP, "full_name", "A", "B")], device=dev)
    run(db, dev, rows, main_values={("employees", EMP, "full_name"): "A"})
    seen = []
    again = run(db, dev, rows, seen=seen, device_last_synced_counter=1,
                main_values={("employees", EMP, "full_name"): "B"})
    assert again.outcome == APPLIED and seen == [] and len(log_rows(db, dev)) == 1


def test_conflict_row_is_logged_without_main_seq_and_listed_for_the_administrator(db, dev):
    add_device(db, dev)
    rows = mk([("set", "employees", EMP, "full_name", "A", "B"), ("set", "employees", OTHER, "nationality", None, "X")],
              device=dev)
    seen = []
    # main_values arrive as the change log's snapshot text, never as a bare Python value: the executor decodes them to
    # answer the device with what main kept (app/sync_executor.py::_answer_with_main_value). Passing "Z" here made the
    # decoder reject a value production never sends (Main, 9 Dec 2026).
    out = run(db, dev, rows, main_values={("employees", EMP, "full_name"): _encode("employees", EMP, "full_name", "Z")},
              seen=seen)
    assert out.outcome == APPLIED and out.conflicts == 1 and len(seen) == 1
    logged = {r.origin_counter: r for r in log_rows(db, dev)}
    assert set(logged) == {1, 2} and logged[1].main_seq is None and logged[2].main_seq is not None
    conflict = db.scalar(select(SyncConflict).where(SyncConflict.device_id == dev))
    assert (conflict.origin_counter, conflict.status) == (1, "pending")
    assert conflict.main_value == _encode("employees", EMP, "full_name", "Z")
    assert db.get(SyncDeviceState, dev).last_counter_received == 2


def test_returned_session_records_names_only_and_consumes_nothing_RET3(db, dev):
    add_device(db, dev, role="assistant_manager")
    rows = mk([("set", "employees", EMP, "full_name", "A", "B"),
               ("set", "employees", EMP, "basic_salary", "SECRET-OLD-91", "SECRET-NEW-92")], device=dev)
    seen = []
    out = run(db, dev, rows, role="assistant_manager", seen=seen)
    assert (out.outcome, out.reason) == (RETURNED_SESSION, "hidden_field") and seen == []
    rec = db.scalar(select(SyncReturnedSession).where(SyncReturnedSession.device_id == dev))
    assert rec.row_count == 2 and "basic_salary" in rec.warning_json
    assert "SECRET-OLD-91" not in rec.warning_json and "SECRET-NEW-92" not in rec.warning_json
    assert log_rows(db, dev) == [] and db.get(SyncDeviceState, dev).last_counter_received == 0


def test_pending_returned_blocks_this_device_only_RET1(db, dev):
    other = dev + "-b"
    add_device(db, dev, role="assistant_manager")
    add_device(db, other)
    bad = mk([("set", "employees", EMP, "basic_salary", "1", "2")], device=dev)
    assert run(db, dev, bad, role="assistant_manager").outcome == RETURNED_SESSION
    good = mk([("set", "employees", EMP, "full_name", "A", "B")], device=dev)
    blocked = run(db, dev, good, role="assistant_manager")
    assert (blocked.outcome, blocked.reason) == (BLOCKED, "returned_pending")
    fine = mk([("set", "employees", EMP, "full_name", "A", "B")], device=other)
    assert run(db, other, fine, device_id=other).outcome == APPLIED


def test_refusals_write_nothing(db, dev):
    rows = mk([("set", "employees", EMP, "full_name", "A", "B")], device=dev)
    assert run(db, dev, rows).reason == "unknown_device"
    add_device(db, dev, status="revoked")
    assert run(db, dev, rows).reason == "device_revoked"
    live = dev + "-l"
    add_device(db, live)
    lrows = mk([("set", "employees", EMP, "full_name", "A", "B")], device=live)
    assert run(db, live, lrows, device_id=live, protocol_version=99).reason == "protocol_version"
    assert run(db, live, lrows, device_id=live, role="assistant_manager").reason == "role_mismatch"
    assert run(db, live, lrows, device_id=live, device_epoch=4).reason == "device_epoch_newer"
    assert run(db, live, lrows, device_id=live, device_last_synced_counter=5).reason == "device_counter_ahead"
    assert run(db, live, lrows, device_id=live, device_epoch=2).reason == "device_epoch_older_decision_needed"
    assert all(r.outcome == REFUSED for r in [run(db, live, lrows, device_id=live, protocol_version=2)])
    assert log_rows(db, dev) == [] and log_rows(db, live) == []
    with pytest.raises(SyncLogError):
        run(db, live, lrows, device_id=live, now=datetime(2026, 11, 28, 9, 0))


def test_ops_apply_parents_first_then_uid_then_counter_L7(db, dev):
    add_device(db, dev)
    other = "12345678-1234-4234-8234-123456789012"
    rows = mk([("create", "leave_records", EMP, "*", None, None),
               ("create", "employees", other, "*", None, None),
               ("create", "leave_types", OTHER, "*", None, None)], device=dev)
    seen = []
    assert run(db, dev, rows, seen=seen).outcome == APPLIED
    assert [s[0] for s in seen] == ["leave_types", "employees", "leave_records"]


def test_import_consumed_refuses_a_gap_a_wrong_link_and_an_edited_row(db, dev):
    rows = mk([("set", "employees", EMP, "full_name", "A", "B"), ("set", "employees", EMP, "full_name", "B", "C")],
              device=dev)
    with pytest.raises(ChainBroken):
        import_consumed(db, rows[1], device_id=dev)  # counter 2 first: a gap
    import_consumed(db, rows[0], device_id=dev)
    with pytest.raises(ChainBroken):
        import_consumed(db, {**rows[1], "prev_hash": "0" * 64}, device_id=dev)
    with pytest.raises(ChainBroken):
        import_consumed(db, {**rows[1], "new_value": "TAMPERED"}, device_id=dev)
    with pytest.raises(SyncLogError):
        import_consumed(db, rows[1], device_id=dev + "x")
    assert len(log_rows(db, dev)) == 1
    import_consumed(db, rows[1], device_id=dev)
    assert len(log_rows(db, dev)) == 2


def test_import_consumed_refuses_a_row_of_another_device_and_writes_nothing(db, dev):
    other = dev + "-o"
    rows = mk([("set", "employees", EMP, "full_name", "A", "B")], device=dev)
    with pytest.raises(SyncLogError, match="another device"):
        import_consumed(db, rows[0], device_id=other)
    assert log_rows(db, dev) == [] and log_rows(db, other) == []
    import_consumed(db, rows[0], device_id=dev)
    assert len(log_rows(db, dev)) == 1


@pytest.mark.parametrize("column,value", [("status", "revoked"), ("role", "assistant_manager")])
def test_step_8_refuses_when_role_or_status_changed_during_the_session(db, dev, column, value):
    # The FOR UPDATE lock stops a second connection from changing the row mid-session, so this drives the
    # re-read the only way left: the same transaction changes the row while ops are applied.
    from sqlalchemy import update
    add_device(db, dev)
    rows = mk([("set", "employees", EMP, "full_name", "A", "B")], device=dev)

    def change_state(d, op):
        db.execute(update(SyncDeviceState).where(SyncDeviceState.device_id == dev).values({column: value}))

    with pytest.raises(SyncLogError, match="changed during the session"):
        run(db, dev, rows, apply_op=change_state, main_values={("employees", EMP, "full_name"): "A"})
    db.rollback()
    assert log_rows(db, dev) == []
