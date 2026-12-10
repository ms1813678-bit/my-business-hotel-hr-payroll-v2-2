"""Names-only record of a push refused after a restore (as relayed by the lead: the device's edits are discarded, nothing applies
automatically, the administrator sees a list of what the device had to re-enter by hand if wanted).

The record holds device, role, time, reason, the two epoch ids, and per row: counter, entity, record uid, field NAME and
operation. It never holds a value, old or new: the tables have no value column. Writer defaults, not Mo decisions: the four
reasons, keeping the record uid (without it the list cannot point at a record), one record per device, reason, device epoch
and highest counter (a retry loop adds nothing). The screen exists: /sync/refused (app/sync_refused_routes.py) shows the list to the
administrator, names only, and its button marks a refusal as entered by hand.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.models import AuditLog, SyncRefusedPush, SyncRefusedPushRow

log = logging.getLogger(__name__)

# The four restore reasons keep their name for the readers that describe a restore refusal; the record itself no longer
# filters on them (Main, 10 Dec 2026).
RESTORE_REASONS = frozenset({"device_epoch_newer", "device_counter_ahead", "device_epoch_older_decision_needed",
                             "epoch_mismatch"})
MAX_ROWS = 5000


def record_refused_push(db, *, device_id, role, reason, device_epoch, main_epoch, rows):
    """Write the record in its own transaction. Never raises: a logging fault must not change the refusal.
    Returns the record id, the existing id for a retry, or None when nothing was written.

    Any reason is recorded, not only the four restore reasons. A push refused for another reason used to leave the
    device with a bare reason string, no record and nothing on the administrator's screen, so the device sat there with
    edits nobody could see or re-enter by hand (Main, 10 Dec 2026). The reason is kept as the refusal named it, cut to
    the column's 64 characters only when a caller passes something longer.
    """
    reason = str(reason or "").strip()
    if not reason:
        return None
    reason = reason[:64]
    try:
        counters = [int(r["origin_counter"]) for r in rows]
        top = max(counters) if counters else 0
        existing = db.scalar(select(SyncRefusedPush.id).where(
            SyncRefusedPush.device_id == device_id, SyncRefusedPush.reason == reason,
            SyncRefusedPush.device_epoch == (device_epoch or ""), SyncRefusedPush.max_origin_counter == top))
        if existing is not None:
            return existing
        head = SyncRefusedPush(device_id=device_id, role=role, reason=reason, device_epoch=device_epoch or "",
                               main_epoch=main_epoch or "", max_origin_counter=top, row_count=len(rows),
                               refused_at=datetime.now(timezone.utc))
        db.add(head)
        db.flush()
        for r in rows[:MAX_ROWS]:
            db.add(SyncRefusedPushRow(push_id=head.id, origin_counter=int(r["origin_counter"]), entity=str(r["entity"]),
                                      uid=str(r["uid"]), field=str(r.get("field") or "*"), op=str(r["op"])))
        db.add(AuditLog(actor="device:" + device_id, action="sync_push_refused_after_restore", entity_type="sync_device",
                        entity_id=device_id, new_value=f"{reason}; rows={len(rows)}",
                        reason="Push refused because of a restore; names only were recorded"))
        db.commit()
        return head.id
    except Exception:   # a logging fault of any kind must not turn the 409 refusal into a 500
        db.rollback()
        # Loud, with the traceback and the reason: a swallowed CheckViolation is how a refused push went unrecorded
        # and the device stopped with nothing to show for it (Main, 10 Dec 2026).
        log.exception("could not record a refused push for device %s reason %s", device_id, reason)
        return None


def open_refused_pushes(db):
    """(record, [rows]) pairs, oldest first, for the administrator."""
    out = []
    for head in db.scalars(select(SyncRefusedPush).where(SyncRefusedPush.status == "open").order_by(SyncRefusedPush.id)).all():
        rows = db.scalars(select(SyncRefusedPushRow).where(SyncRefusedPushRow.push_id == head.id)
                          .order_by(SyncRefusedPushRow.origin_counter, SyncRefusedPushRow.id)).all()
        out.append((head, rows))
    return out


def mark_reviewed(db, *, push_id, reviewed_by, now=None):
    """The administrator has seen the list. Changes status, reviewer and time only. Caller owns the transaction."""
    if not isinstance(reviewed_by, str) or not reviewed_by.strip():
        raise ValueError("administrator_required")
    head = db.get(SyncRefusedPush, push_id, with_for_update=True)
    if head is None:
        raise ValueError("not_found")
    if head.status != "open":
        raise ValueError("already_reviewed")
    head.status, head.reviewed_by, head.reviewed_at = "reviewed", reviewed_by.strip(), now or datetime.now(timezone.utc)
    db.flush()
    return head
