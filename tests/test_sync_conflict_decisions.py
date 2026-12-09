"""Conflict-decision recording: idempotence, as_decided, audit without values.

Fake-session unit tests for the decision logic. The FOR UPDATE lock is asserted on the fake;
real row locking is covered by tests/test_sync_conflict_decisions_pg.py.
"""
from datetime import datetime, timezone

import pytest

from app.sync_change_log import SyncLogError
from app.sync_conflict_decisions import apply_decision

T0 = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)


class Row:
    def __init__(self, **kw):
        self.__dict__.update(dict(
            id=5, device_id="dev-1", origin_counter=7, entity="employees",
            uid="12345678-1234-4234-8234-123456789012", field="full_name",
            reason="same_field_changed", device_old_value="A",
            device_new_value="B", main_value="Z", status="pending",
            decided_by=None, decided_at=None))
        self.__dict__.update(kw)


class FakeDB:
    def __init__(self, row):
        self._row, self.added = row, []

    def get(self, model, key, with_for_update=False):
        assert with_for_update and key == self._row.id
        return self._row

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        pass


def test_accept_applies_once_as_decided_and_records_the_decision():
    row, seen = Row(), []
    db = FakeDB(row)
    out = apply_decision(db, 5, decision="accept", decided_by="system_admin",
                         apply_op=lambda d, op, as_decided=False: seen.append((op, as_decided)),
                         now=T0)
    assert out.status == "accepted" and out.decided_by == "system_admin" and out.decided_at == T0
    assert len(seen) == 1 and seen[0][1] is True and seen[0][0].new_value == "B"
    audit = db.added[-1]
    assert audit.action == "sync_conflict_decision" and audit.new_value == "accept"
    assert "B" not in (audit.reason or "") and "Z" not in (audit.reason or "")  # E5: no values


def test_second_decision_is_a_noop_and_never_reapplies():
    row = Row(status="accepted", decided_by="system_admin", decided_at=T0)
    db, seen = FakeDB(row), []
    out = apply_decision(db, 5, decision="reject", decided_by="other_admin",
                         apply_op=lambda d, op, as_decided=False: seen.append(op), now=T0)
    assert out is row and out.status == "accepted" and seen == [] and db.added == []


def test_reject_applies_nothing_and_records_rejected():
    row, seen = Row(), []
    db = FakeDB(row)
    out = apply_decision(db, 5, decision="reject", decided_by="system_admin",
                         apply_op=lambda d, op, as_decided=False: seen.append(op), now=T0)
    assert out.status == "rejected" and seen == []


def test_accept_of_edit_on_deleted_without_a_snapshot_is_refused_and_does_not_consume_the_conflict():
    """It used to pin that accept is refused because no undelete rule existed (plan v3, D4). Accept now undeletes from
    the device's snapshot (Mo, 27 Nov 2026 (2); Main, 9 Dec 2026, (ج)), so what this pins is the one case that still
    cannot be accepted: a conflict with no stored snapshot. The refusal must not consume the conflict, and reject still
    works on it."""
    row = Row(reason="edit_on_deleted", record_snapshot=None)
    db = FakeDB(row)
    with pytest.raises(SyncLogError):
        apply_decision(db, 5, decision="accept", decided_by="system_admin",
                       apply_op=lambda d, op, as_decided=False: None, now=T0)
    assert row.status == "pending"  # the refusal must not consume the conflict
    out = apply_decision(db, 5, decision="reject", decided_by="system_admin",
                         apply_op=lambda d, op, as_decided=False: None, now=T0)
    assert out.status == "rejected"


def test_accept_of_edit_on_deleted_applies_the_undelete_ops_in_order():
    from app.snapshot_codec import encode_snapshot
    uid = "12345678-1234-4234-8234-123456789012"
    snapshot = encode_snapshot("employees", uid, {"full_name": "A", "nationality": "Egyptian"}).decode("utf-8")
    row = Row(reason="edit_on_deleted", uid=uid, record_snapshot=snapshot)
    db, seen = FakeDB(row), []
    out = apply_decision(db, 5, decision="accept", decided_by="system_admin",
                         apply_op=lambda d, op, as_decided=False: seen.append(op), now=T0)
    assert [o.kind for o in seen] == ["create", "set", "set"] and out.status == "accepted"
    assert seen[0].field == "*" and seen[-1].new_value == "B"


def test_delete_against_edit_accept_produces_the_delete_op():
    row = Row(reason="delete_against_edit", field="*", device_new_value=None)
    db, seen = FakeDB(row), []
    apply_decision(db, 5, decision="accept", decided_by="system_admin",
                   apply_op=lambda d, op, as_decided=False: seen.append(op), now=T0)
    assert len(seen) == 1 and seen[0].kind == "delete"


def test_bad_inputs_are_refused_before_any_write():
    row = Row()
    db = FakeDB(row)
    with pytest.raises(SyncLogError):
        apply_decision(db, 5, decision="maybe", decided_by="system_admin",
                       apply_op=lambda d, op, as_decided=False: None, now=T0)
    with pytest.raises(SyncLogError):
        apply_decision(db, 5, decision="accept", decided_by="",
                       apply_op=lambda d, op, as_decided=False: None, now=T0)
    with pytest.raises(SyncLogError):
        apply_decision(db, 5, decision="accept", decided_by="system_admin",
                       apply_op=lambda d, op, as_decided=False: None,
                       now=datetime(2026, 11, 28, 10, 0))
    assert row.status == "pending" and db.added == []
