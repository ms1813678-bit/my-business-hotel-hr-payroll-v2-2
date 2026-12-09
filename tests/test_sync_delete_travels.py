"""A delete made on main travels to a device, and a stale row cannot bring the record back.

Mo, 5 Dec 2026 (50): what is deleted on main must reach the other devices. The row that carries a delete has no field,
so the column rule cannot judge it: it is let through for an entity the role may see at all, the device removes the
record, and a tombstone keeps it removed.
"""
import uuid

import pytest
from sqlalchemy import select

from app.models import Employee, LeaveRecord, SyncChangeLog, SyncConflict, SyncDeviceTombstone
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


def test_main_deletes_through_the_orm_and_the_device_removes_the_record_and_cannot_rebuild_it(wired):
    env = wired
    """From the other end: an ORM delete on main becomes a marker in the pull answer, the device removes the record, and
    a second device starting from zero does not build it either (Mo, 5 Dec 2026 (50))."""
    from app.models import Employee
    from app.sync_device_pull import apply_pull_page
    from app.sync_device_client import APPLIED, DeviceState

    hdr = {"X-Sync-Device": env.asst, "Authorization": "Bearer tok-" + env.asst}
    base = _main_edits_base(env)
    with env.factory() as db:
        emp = db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid))
        db.delete(emp)
        db.commit()
    status, body = real("GET", "/sync/pull", params={"since": base, "limit": 1000}, headers=hdr)
    assert status == 200, body
    # The record was created earlier in this database, so its create marker is in the same range; the delete is the one
    # this test made, and it comes last.
    marker = [r for r in body["rows"] if r["uid"] == env.emp_uid and r["field"] == "*" and r["op"] == "delete"]
    assert len(marker) == 1, body["rows"]

    # A device that already holds the record applies the page and loses it.
    state = st(env.asst, last_main_seq=base)
    state.role = "assistant_manager"
    assert apply_pull_page(env.factory, state, body).kind == APPLIED
    with env.factory() as db:
        assert db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid)) is None
        assert db.scalar(select(SyncDeviceTombstone.id).where(SyncDeviceTombstone.uid == env.emp_uid)) is not None


def _main_edits_base(env):
    """The counter a device would hold before this delete: everything main already numbered."""
    from sqlalchemy import func
    from app.models import SyncChangeLog
    with env.factory() as db:
        return db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0


def test_a_create_marker_clears_the_tombstone_so_the_record_can_come_back(env):
    """An accepted undelete on main sends a marked create; the device must forget the delete first, or its own
    tombstone keeps the record away forever (Main, 9 Dec 2026, decision (ج))."""
    with env.factory() as db:
        _apply_row(db, _row("*", "delete", uid=env.emp_uid), {}, None)
        db.commit()
    with env.factory() as db:
        assert db.scalar(select(SyncDeviceTombstone.id).where(SyncDeviceTombstone.uid == env.emp_uid)) is not None
        assert _apply_row(db, _row("*", "create", uid=env.emp_uid), {}, None) is False
        db.commit()
    with env.factory() as db:
        assert db.scalar(select(SyncDeviceTombstone.id).where(SyncDeviceTombstone.uid == env.emp_uid)) is None, \
            "the tombstone is gone, so the record's rows can rebuild it"


def test_a_changed_permission_definition_is_recorded_once_and_never_stops_the_device(env):
    """Main, 9 Dec 2026: the device keeps syncing, but the change is recorded where the sync screen shows it."""
    from app.models import AuditLog
    from app.sync_device_pull import apply_pull_page
    from app.sync_device_client import APPLIED

    state = st(env.asst, last_main_seq=0)
    state.role = "assistant_manager"
    state.scope_version = "old-definition"
    page = {"protocol_version": 1, "main_epoch": None, "rows": [], "last_main_seq": 0, "has_more": False,
            "scope_version": "new-definition"}
    assert apply_pull_page(env.factory, state, page).kind == APPLIED
    assert state.scope_version == "new-definition"
    assert state.last_main_seq == 0, "the device moved on: the banner never blocks a pull"
    with env.factory() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "sync_scope_changed")).all()
        assert len(rows) == 1 and rows[0].old_value == "old-definition" and rows[0].new_value == "new-definition"
    # The same answer again is not a second change.
    state.scope_version = "new-definition"
    assert apply_pull_page(env.factory, state, page).kind == APPLIED
    with env.factory() as db:
        assert len(db.scalars(select(AuditLog).where(AuditLog.action == "sync_scope_changed")).all()) == 1


def test_an_unknown_refusal_code_leaves_the_sentence_to_the_screen():
    """Main, 9 Dec 2026: the generic line used to be returned for the unmapped code '1', so a screen's own sentence
    never appeared and every refusal read "unexpected error". The screen's sentence comes first; the generic line is
    for a screen that has none."""
    from app.refusal_messages import GENERIC_CODE, GENERIC_SENTENCE, sentence_for_code
    screen_table = {"leave_overdraft": "الرصيد لا يكفي."}
    assert sentence_for_code("leave_overdraft", screen_table) == "الرصيد لا يكفي."
    assert sentence_for_code(GENERIC_CODE, screen_table) == "", "the screen's own sentence shows instead"
    assert sentence_for_code(None, screen_table) == ""
    assert sentence_for_code("nobody_mapped_this", {}) == ""
    assert sentence_for_code("leave_overdraft", {"leave_overdraft": GENERIC_SENTENCE}) == GENERIC_SENTENCE


# ---- a delete made on a DEVICE (Main, 9 Dec 2026) ---------------------------------------------------------------

def test_a_delete_made_on_a_device_reaches_main_and_the_other_devices(wired):
    """From the device end: the assistant deletes a draft on its own device, main drops the record, and the marker
    reaches a third device, which keeps the record away.

    What this does not prove: the third device shares this database, so what is shown for it is that the marker arrived
    in its pull page and that applying the page leaves a tombstone - not that a separate store's row disappeared. The
    device's own journal writing the delete marker is pinned in tests/test_sync_journal_hook.py (department delete).
    """
    from app.sync_device_client import APPLIED
    from app.sync_device_pull import apply_pull_page
    from tests.test_sync_stage4_push import leave_session, push

    env = wired
    d, u, rows = leave_session(env, env.asst)
    first = push(env, env.asst, rows)
    assert first.status_code == 200 and first.json()["outcome"] == "applied", first.text
    with env.factory() as db:
        assert db.scalar(select(LeaveRecord.id).where(LeaveRecord.sync_uid == u)) is not None

    base = _main_edits_base(env)      # what a third device already holds before the delete
    second = push(env, env.asst, [d.row("delete", "leave_records", u)], device_last_synced_counter=len(rows))
    assert second.status_code == 200 and second.json()["outcome"] == "applied", second.text
    assert second.json()["conflicts"] == 0
    with env.factory() as db:
        assert db.scalar(select(LeaveRecord.id).where(LeaveRecord.sync_uid == u)) is None, "main dropped the record"
        marker = db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == env.asst,
                                                       SyncChangeLog.uid == u, SyncChangeLog.op == "delete")).one()
        assert marker.main_seq is not None, "numbered, so it is exported to the other devices"

    hdr = {"X-Sync-Device": env.adm, "Authorization": "Bearer tok-" + env.adm}
    status, body = real("GET", "/sync/pull", params={"since": base, "limit": 1000}, headers=hdr)
    assert status == 200, body
    assert [r for r in body["rows"] if r["uid"] == u and r["op"] == "delete"], body["rows"]
    state = st(env.adm, last_main_seq=base)
    state.role = "system_admin"
    assert apply_pull_page(env.factory, state, body).kind == APPLIED
    with env.factory() as db:
        assert db.scalar(select(LeaveRecord.id).where(LeaveRecord.sync_uid == u)) is None
        assert db.scalar(select(SyncDeviceTombstone.id).where(SyncDeviceTombstone.uid == u)) is not None


def test_an_edit_on_main_after_the_device_synced_turns_its_delete_into_a_pending_conflict(wired):
    """An edit main made after the device's last sync wins over the device's delete: nothing is deleted, the row lands
    in the manager's pending conflicts as delete_against_edit, and the record keeps main's value (Main, 9 Dec 2026).

    What this does not prove: the rendered conflict screen. It reads the same pending rows through conflict_dict, which
    is where the accept/reject buttons come from; the HTML itself is rendered with rows in
    tests/test_sync_conflicts_screen.py.
    """
    from app.sync_conflict_decisions import conflict_dict
    from app.sync_status_routes import ACCEPT_REASONS
    from tests.test_sync_stage4_push import leave_session, push

    env = wired
    d, u, rows = leave_session(env, env.asst)
    assert push(env, env.asst, rows).json()["outcome"] == "applied"
    with env.factory() as db:
        db.scalars(select(LeaveRecord).where(LeaveRecord.sync_uid == u)).one().reason = "changed on main"
        db.commit()

    second = push(env, env.asst, [d.row("delete", "leave_records", u)], device_last_synced_counter=len(rows))
    assert second.status_code == 200 and second.json()["outcome"] == "applied", second.text
    assert second.json()["conflicts"] == 1
    with env.factory() as db:
        assert db.scalar(select(LeaveRecord.reason).where(LeaveRecord.sync_uid == u)) == "changed on main"
        row = db.scalars(select(SyncConflict).where(SyncConflict.uid == u)).one()
        assert row.reason == "delete_against_edit" and row.status == "pending"
        assert conflict_dict(row)["kind"] == "delete"
        assert row.reason in ACCEPT_REASONS      # the manager may accept it: accepting runs the device's delete


def test_apply_op_names_a_delete_for_a_missing_record_instead_of_crashing(env):
    """The planner answers a missing record before it is applied, so this guard is the second line: it names the case
    and refuses the session instead of failing on a None."""
    from types import SimpleNamespace
    from app.sync_apply_writer import OpRefused, apply_op

    with env.factory() as db:
        with pytest.raises(OpRefused) as caught:
            apply_op(db, SimpleNamespace(kind="delete", entity="leave_records", uid=str(uuid.uuid4()),
                                         origin_counter=3, origin_device_id=env.adm, field="*"))
        assert caught.value.reason == "record_not_found" and caught.value.counter == 3
