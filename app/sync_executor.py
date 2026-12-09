"""Sync executor (item 6, part 2): apply ONE device session on the main device.

The caller owns the HTTP/session boundary and passes an open SQLAlchemy
session; this module NEVER commits. Everything below runs in the caller's
single transaction, so any raise rolls the whole session back (rule 6,
physical interruption). A policy violation is different: the pure planner
returns RETURNED and this module records a SyncReturnedSession instead of
applying anything (rule 6 as written in SYNC_DESIGN).

Order inside the transaction (plan v3, sections C/L as amended):
  1. lock the device-state row FOR UPDATE; refuse a revoked device;
  2. restore_guard (rule 9) before any row is looked at;
  3. a pending returned session blocks THIS device only (RET1);
  4. plan_session (pure) -> RETURNED: record names-only warning, stop;
  5. plan_to_ops; apply ops sorted by (ENTITY_RANK, entity, uid, origin_counter) (L7).
     The writer re-verifies each op's plan-time base in its UPDATE (A5); a base that moved
     meanwhile becomes a "base_moved" conflict instead of an overwrite. Each op writes inside a
     SAVEPOINT: a unique collision with another record (national_id, fingerprint_id, code) becomes
     a recorded "unique_collision" conflict instead of rolling the session back, so the device is
     never wedged resending a row that can only 409 again;
  6. record conflicts and already-deleted rows so the device counter chain
     continues without a gap (SYNC_DESIGN section 9);
  7. import every consumed row into the main change log with its original counter (import_consumed),
     stamp main_seq on the APPLIED rows only (a conflicted or already-deleted row must not reach other
     devices), advance the device counter, stamp received_at (rule 10);
  8. re-read the device-state row and refuse if the role or status changed since step 1.

The device-state row stays locked FOR UPDATE from step 1 to the caller's commit, and revoke_device takes the
same lock, so a revocation made meanwhile waits until this session commits and is applied to the NEXT session.
Step 8 is a belt-and-braces check of that, not a substitute for the lock.

Open items, not built here: an administrator alert when a session is returned (no alert channel exists yet);
stamping main_seq on a conflict row once an administrator accepts it (belongs to the decision wiring).

``apply_op`` is injected: this module does not invent business writes.
Salary ops are refused by the caller-provided applier until the
effective_date/reason gap (plan v3, D6) is closed; see the review questions.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import SyncConflict, SyncDeviceState, SyncReturnedSession
from app.sync_apply import READY, RETURNED, plan_session
from app.sync_apply_ops import PLAN_BASES_KEY, BaseMoved, CreateInsertFailed, plan_to_ops, returned_record
from app.sync_change_log import SyncLogError, import_consumed, stamp_main_seq
from app.sync_rules import ADMIT, restore_guard

APPLIED, RETURNED_SESSION, REFUSED, BLOCKED = "applied", "returned", "refused", "blocked"
# SQLSTATE of a unique-constraint violation. Only this one becomes a recorded conflict; every
# other database rejection (NOT NULL, foreign key, check) still refuses the whole session (rule 6).
UNIQUE_VIOLATION_SQLSTATE = "23505"


def _sqlstate(exc):
    orig = getattr(exc, "orig", None)
    return getattr(orig, "sqlstate", None) or getattr(getattr(orig, "diag", None), "sqlstate", None)
# One fixed order for applying ops: parents before children (departments and leave types, then employees, then
# leave records), then uid, then counter. Every session uses the same order, so two sessions cannot lock rows
# crossways (L7). Proposal: a delete of a parent and its child in one session needs the reverse order (open item).
ENTITY_RANK = {"departments": 0, "leave_types": 0, "employees": 1, "leave_records": 2, "salary_change_notices": 2}
PROTOCOL_VERSION = 1


@dataclass(frozen=True)
class SessionResult:
    outcome: str
    reason: str = "ok"
    last_counter: int = 0
    conflicts: int = 0
    session_digest: str | None = None


def _aware(now):
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise SyncLogError("now must be a timezone-aware datetime from the main device clock")
    return now.astimezone(timezone.utc)


def _answer_with_main_value(db, entity, uid, field, main_value):
    """Queue main's own change row for a field the device lost, so the next pull brings main's value to that device.

    A conflicted row is consumed without a main_seq stamp, so the device never hears what main kept and goes on showing
    the value that lost. Main answers with its own row (new value = what main holds), the conflict row stays pending for
    the decision screen, and the device converges on the value the payroll report already shows (Main, 9 Dec 2026).
    """
    from app.sync_apply_writer import CORRECTIONS_KEY
    from app.sync_change_log import value_of
    # main_value arrives as the log's snapshot text; the correction is written with a typed value like every other main
    # row, so it is decoded first (encoding it again would send the device a string that holds the snapshot JSON).
    typed = value_of(main_value, entity, uid, field)
    db.info.setdefault(CORRECTIONS_KEY, []).append((entity, uid, field, typed, typed))


def apply_session(db, *, device_id, role, rows, applied, main_values, main_deleted,
                  main_touched, may_edit, apply_op, main_epoch, device_epoch,
                  device_last_synced_counter, protocol_version, now, record_snapshots=None):
    """Apply one session in the caller's transaction. Returns SessionResult.

    rows/applied/main_* are exactly plan_session's inputs. ``apply_op(db, op)``
    performs one business write and raises on any validation failure.
    ``now`` must come from the MAIN device clock, never the device's (D9).
    """
    now = _aware(now)
    if protocol_version != PROTOCOL_VERSION:
        return SessionResult(REFUSED, "protocol_version")
    state = db.get(SyncDeviceState, device_id, with_for_update=True)
    if state is None:
        return SessionResult(REFUSED, "unknown_device")
    if state.role != role:
        return SessionResult(REFUSED, "role_mismatch")
    if state.status != "active":
        return SessionResult(REFUSED, "device_revoked")
    guard = restore_guard(main_epoch=main_epoch, device_epoch=device_epoch,
                          main_known_counter=state.last_counter_received,
                          device_last_counter=device_last_synced_counter)
    if guard.decision != ADMIT:
        return SessionResult(REFUSED, guard.reason)
    pending = db.scalar(select(SyncReturnedSession).where(
        SyncReturnedSession.device_id == device_id,
        SyncReturnedSession.status == "returned"))
    if pending is not None:
        return SessionResult(BLOCKED, "returned_pending")
    plan = plan_session(role=role, device_id=device_id, rows=rows, applied=applied,
                        last_counter=state.last_counter_received, main_values=main_values,
                        main_deleted=main_deleted, main_touched=main_touched, may_edit=may_edit)
    if plan.status == RETURNED:
        rec = returned_record(plan, device_id=device_id, rows=rows, received_at=now)
        db.add(SyncReturnedSession(
            device_id=device_id, session_digest=rec["session_digest"],
            row_count=rec["row_count"], warning_json=json.dumps(rec["warning"], sort_keys=True),
            received_at=now, status="returned"))
        db.flush()
        return SessionResult(RETURNED_SESSION, rec["warning"]["reason"],
                             session_digest=rec["session_digest"])
    if plan.status != READY:  # defensive: plan_session returns only the two statuses
        raise SyncLogError("unknown plan status")
    ops = plan_to_ops(plan, device_id=device_id,
                      applied_last_counter=state.last_counter_received, received_at=now)
    db.info[PLAN_BASES_KEY] = dict(main_values)   # A5: the writer re-verifies these in its UPDATE
    created_here = {(o.entity, o.uid) for o in ops.ops if o.kind == "create"}
    late = []   # (op, reason, main_value): ops turned into recorded conflicts after planning
    for op in sorted(ops.ops, key=lambda o: (ENTITY_RANK[o.entity], o.entity, o.uid, o.origin_counter)):  # L7 lock order
        # Each op writes inside a SAVEPOINT: on PostgreSQL one failed statement aborts the whole
        # transaction, so without it a single colliding op would take the session down with it.
        # The savepoint rolls back only this op, its EmployeeChange/AuditLog rows included.
        try:
            with db.begin_nested():
                apply_op(db, op)
        except CreateInsertFailed as failed:
            # follow-up rows for a new record whose insert already collided this session:
            # consumed like the colliding op itself, imported unstamped, chain continues
            late.append((failed.op, "unique_collision", None))
        except BaseMoved as moved:
            # same reason the planner gives when it sees the moved base: the field changed on main
            # under the device. ck_sync_conflicts_reason allows no other name for it.
            late.append((moved.op, "same_field_changed", moved.main_value))
        except IntegrityError as exc:
            if _sqlstate(exc) != UNIQUE_VIOLATION_SQLSTATE:
                raise   # a real database fault: the session refuses and the device resends
            # The device's value collides with a UNIQUE field of ANOTHER record (national_id,
            # fingerprint_id, code). Record it like a moved base - imported unstamped - so the
            # device's counter chain continues and the corrected value arrives later as a NEW row.
            # main_value is the plan-time base of the TARGET record, which the failed op never moved.
            late.append((op, "unique_collision", main_values.get((op.entity, op.uid, op.field))))
            if (op.entity, op.uid) in created_here:
                # A failed INSERT: the record's EARLIER rows this session (create marker and the
                # sets accumulated into the pending record) wrote nothing, and they must not
                # propagate either - a stamped set-row for a record main never inserted would stop
                # another device's pull page (record_not_found). Consumed unstamped too (reviewer 2).
                late.extend((e, "unique_collision", None) for e in ops.ops
                            if (e.entity, e.uid) == (op.entity, op.uid)
                            and e.origin_counter < op.origin_counter
                            and all(e.origin_counter != x.origin_counter for x, _, _ in late))
    for op, reason, main_value in late:
        db.add(SyncConflict(
            device_id=device_id, origin_counter=op.origin_counter, entity=op.entity,
            uid=op.uid, field=op.field, reason=reason,
            device_old_value=op.old_value, device_new_value=op.new_value,
            main_value=main_value, status="pending", received_at=now))
        if reason == "same_field_changed" and main_value is not None:
            _answer_with_main_value(db, op.entity, op.uid, op.field, main_value)
    for c in ops.conflicts:
        main_value = main_values.get((c["entity"], c["uid"], c["field"]))
        # The device's full copy of the record travels with the session, so a conflict about a record main deleted can
        # be resolved by rebuilding it: main has no values of its own for a row it deleted (Main, 9 Dec 2026, (ج)).
        snapshot = (record_snapshots or {}).get(c["uid"]) if c["reason"] in (
            "edit_on_deleted", "create_on_deleted") else None
        db.add(SyncConflict(
            device_id=device_id, origin_counter=c["origin_counter"], entity=c["entity"],
            uid=c["uid"], field=c["field"], reason=c["reason"],
            device_old_value=c["old_value"], device_new_value=c["new_value"],
            main_value=main_value, record_snapshot=snapshot,
            status="pending", received_at=now))
        if c["reason"] == "same_field_changed" and main_value is not None:
            _answer_with_main_value(db, c["entity"], c["uid"], c["field"], main_value)
    db.flush()
    # Section 9 duty: consumed rows (applied, conflicted, already-deleted) are
    # recorded in the main change log so the device counter chain has no gap.
    # A moved row is consumed exactly like a planner conflict: imported so the device's counter
    # chain continues without a gap (its next session chains on it), but never main_seq-stamped,
    # so it does not propagate (reviewer 7 on A5 v1).
    moved_counters = {op.origin_counter for op, _, _ in late}
    applied_ids = {id(r) for r in plan.apply if r["origin_counter"] not in moved_counters}
    consumed = list(plan.apply) + [r for r, _ in plan.conflicts] + list(plan.already_deleted)
    stamped = []
    for r in sorted(consumed, key=lambda r: r["origin_counter"]):
        log_row = import_consumed(db, r, device_id=device_id)
        if id(r) in applied_ids:
            stamped.append(log_row)
    stamp_main_seq(db, stamped)
    db.refresh(state)
    if state.role != role or state.status != "active":
        raise SyncLogError("device role or status changed during the session")
    state.last_counter_received = ops.last_counter
    state.last_received_at = now
    db.flush()
    return SessionResult(APPLIED, "ok", last_counter=ops.last_counter,
                         conflicts=len(ops.conflicts) + len(late), session_digest=ops.session_digest)
