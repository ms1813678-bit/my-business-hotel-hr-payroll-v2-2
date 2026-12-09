"""A delete made on main travels to a device, and a stale row cannot bring the record back.

Mo, 5 Dec 2026 (50): what is deleted on main must reach the other devices. The row that carries a delete has no field,
so the column rule cannot judge it: it is let through for an entity the role may see at all, the device removes the
record, and a tombstone keeps it removed.
"""
import uuid

import pytest
from sqlalchemy import select

from app.models import Employee, SyncDeviceTombstone
from app.sync_device_export import filter_rows, marker_entities
from app.sync_device_pull import _Refused, _apply_row, _build_pending
from tests.test_sync_device_client import real, st, wired  # noqa: F401
from tests.test_sync_stage4_push import env  # noqa: F401


def _row(field, op, value=None, seq=9, uid="11111111-1111-4111-8111-111111111111"):
    return {"entity": "employees", "uid": uid, "field": field, "value": value, "op": op, "main_seq": seq,
            "origin_device_id": "main", "origin_counter": 1, "restore_epoch": None}


def test_the_export_carries_op_and_lets_a_marker_through_only_when_asked():
    rows = [_row("*", "delete"), _row("full_name", "set", "A", seq=10)]
    kept = filter_rows(rows, "assistant_manager", markers=marker_entities("assistant_manager"))
    assert [(r["field"], r["op"]) for r in kept] == [("*", "delete"), ("full_name", "set")]
    # The call every existing reader makes is unchanged: a marker is dropped, so nothing that was not sent before is
    # sent now by accident.
    assert [r["field"] for r in filter_rows(rows, "assistant_manager")] == ["full_name"]


def test_a_marker_travels_only_for_an_entity_the_role_may_see():
    # The assistant may not see salary change notices at all, so no marker for them reaches its device
    # (Mo, 23 Nov 2026: what a role may not see never goes to its device).
    assert "salary_change_notices" not in marker_entities("assistant_manager")
    assert "employees" in marker_entities("assistant_manager")


def test_a_delete_marker_removes_the_record_and_leaves_a_tombstone(env):
    with env.factory() as db:
        assert db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid)) is not None
        assert _apply_row(db, _row("*", "delete", uid=env.emp_uid), {}, None) is False
        db.commit()
    with env.factory() as db:
        assert db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid)) is None, "the record is gone"
        stone = db.scalar(select(SyncDeviceTombstone).where(SyncDeviceTombstone.uid == env.emp_uid))
        assert stone is not None and stone.entity == "employees"


def test_a_later_row_does_not_rebuild_a_deleted_record(env):
    with env.factory() as db:
        _apply_row(db, _row("*", "delete", uid=env.emp_uid), {}, None)
        db.commit()
    with env.factory() as db:
        with pytest.raises(_Refused) as caught:
            _build_pending(db, "employees", env.emp_uid,
                           {"full_name": "Back", "position": "x", "basic_salary": 1, "daily_hours": 8,
                            "hire_date": "2026-01-01"})
        assert caught.value.reason == "record_deleted_on_main"
        assert db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid)) is None


def test_a_delete_for_a_record_this_device_never_had_still_leaves_a_tombstone(env):
    missing = str(uuid.uuid4())
    with env.factory() as db:
        assert _apply_row(db, _row("*", "delete") | {"uid": missing}, {}, None) is False
        db.commit()
    with env.factory() as db:
        assert db.scalar(select(SyncDeviceTombstone.id).where(SyncDeviceTombstone.uid == missing)) is not None
