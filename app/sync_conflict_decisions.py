"""Record and apply ONE administrator decision on ONE sync conflict (item 6).

Depends on diff 1 (SyncConflict). The caller owns the transaction; this
module never commits. Rules (SYNC_DESIGN 3/4, sync_rules.resolve_conflict):

- the conflict row is locked FOR UPDATE and must still be ``pending``;
  a second decision (double click, retry, second administrator) is a no-op
  that returns the recorded outcome, never a second application;
- accept/reject semantics come ONLY from resolve_conflict: accept exists for same_field_changed (set),
  delete_against_edit (delete) and edit_on_deleted (an explicit undelete: a marked create plus the record's values from
  the snapshot the device sent, Main 9 Dec 2026 decision (ج)). create_on_deleted still has no accept, and an
  edit_on_deleted conflict with no stored snapshot cannot be accepted at all -- the screen must say why;
- an accepted op is applied with ``as_decided=True``: the executor-side
  applier must NOT re-run the base-version check against it, because the
  device old_value legitimately differs from the current main value
  (sync_rules executor note); re-checking would re-conflict it forever;
- OPEN (a decision for the owner, not made here): whether an accept must first check that main's value
  is still the one the administrator saw when the conflict was listed (a stale-conflict check);
- the decision is written to AuditLog in the same transaction, with actor,
  decision and conflict identity -- never with field values (plan v3, E5).
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.models import AuditLog, SyncConflict
from app.sync_change_log import SyncLogError
from app.sync_rules import ACCEPT, REJECT, resolve_conflict


def conflict_dict(row):
    """The dict shape resolve_conflict() requires, from a SyncConflict row."""
    kind = {"same_field_changed": "set", "delete_against_edit": "delete",
            "edit_on_deleted": "set"}.get(row.reason)
    return {"reason": row.reason, "kind": kind, "entity": row.entity, "uid": row.uid,
            "field": row.field, "old_value": row.device_old_value,
            "new_value": row.device_new_value, "origin_device_id": row.device_id,
            "origin_counter": row.origin_counter, "record_snapshot": getattr(row, "record_snapshot", None)}


def apply_decision(db, conflict_id, *, decision, decided_by, apply_op, now):
    """Apply and record one decision. Returns the SyncConflict row.

    ``apply_op(db, op, as_decided=True)`` performs the business write for an
    accepted conflict. ``now`` is the main device's clock (rule 10 family).
    """
    if decision not in (ACCEPT, REJECT):
        raise SyncLogError("decision must be accept or reject")
    if not isinstance(decided_by, str) or not decided_by:
        raise SyncLogError("decided_by must name the deciding administrator")
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise SyncLogError("now must be a timezone-aware datetime")
    row = db.get(SyncConflict, conflict_id, with_for_update=True)
    if row is None:
        raise SyncLogError("conflict does not exist")
    if row.status != "pending":
        return row  # already decided: idempotent no-op, never re-apply
    ops = resolve_conflict(conflict_dict(row), decision)  # () for reject
    for op in ops:
        apply_op(db, op, as_decided=True)
    row.status = "accepted" if decision == ACCEPT else "rejected"
    row.decided_by = decided_by
    row.decided_at = now.astimezone(timezone.utc)
    db.add(AuditLog(actor=decided_by, action="sync_conflict_decision",
                    entity_type="sync_conflicts", entity_id=str(row.id),
                    old_value=None, new_value=decision,
                    reason=f"{row.reason} device={row.device_id} counter={row.origin_counter}"))
    db.flush()
    return row
