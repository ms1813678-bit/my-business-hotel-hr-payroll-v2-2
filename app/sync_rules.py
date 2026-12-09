"""Sync part 1b-ii (pure): three small decisions from docs/SYNC_DESIGN.md, no database, no network, not wired.

- restore_guard (rule 9): may this device sync with this main right now.
- resolve_conflict (rule 3, 4): what the administrator's accept or reject turns into.
- resolve_duplicate_code (rule 7): the code the main gives when an offline device created a code already taken.

Technical shapes only. Every rule's business meaning stays as SYNC_DESIGN states it; the choices marked
"proposal" below are not decided by the owner.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import NamedTuple

from app.sync_apply_ops import Op
from app.sync_change_log import SyncLogError

# ---- rule 9: restore guard ------------------------------------------------------------------------------

ADMIT = "admit"
REFUSE = "refuse"


@dataclass(frozen=True)
class GuardResult:
    decision: str
    reason: str  # ok | device_epoch_newer | device_counter_ahead | device_epoch_older_decision_needed


def _nonneg(v, label):
    if type(v) is not int or v < 0:
        raise SyncLogError(label + " must be a non-negative integer")
    return v


def restore_guard(*, main_epoch, device_epoch, main_known_counter, device_last_counter):
    """Refuse unless the device and main agree on history. Pure; the refusal text is the caller's.

    main_known_counter: highest counter of this device that main holds. device_last_counter: the highest counter the
    device believes main holds (its last SYNCED counter), NOT its latest local counter: pending unsent rows make the
    local counter legitimately ahead, and using it would refuse every normal sync. A device ahead of main's record, or on a newer epoch, may hold changes main lost in a restore:
    never admitted. A device on an OLDER epoch than main (main was restored after the device last synced) is also
    refused until the administrator decides what happens to its pre-restore edits (SYNC_DESIGN open item; this
    refusal is a proposal, not an owner decision). Checks run in that order, first match wins.
    """
    me, de = _nonneg(main_epoch, "main_epoch"), _nonneg(device_epoch, "device_epoch")
    mk, dl = _nonneg(main_known_counter, "main_known_counter"), _nonneg(device_last_counter, "device_last_counter")
    if de > me:
        return GuardResult(REFUSE, "device_epoch_newer")
    if dl > mk:
        return GuardResult(REFUSE, "device_counter_ahead")
    if de < me:
        return GuardResult(REFUSE, "device_epoch_older_decision_needed")
    return GuardResult(ADMIT, "ok")


# ---- rules 3 and 4: administrator decision on one conflict ----------------------------------------------

ACCEPT, REJECT = "accept", "reject"
_ACCEPTABLE = {"same_field_changed": "set", "delete_against_edit": "delete"}


def _undelete_ops(conflict):
    """Accepting an edit on a deleted record: bring the record back, then write the device's edit on top.

    Mo, 27 Nov 2026 (2): the manager decides, so accept has to work. Main deleted the row and keeps no values for it, so
    the record is rebuilt from the device's own copy, which travelled with the session and is stored on the conflict
    (Main, 9 Dec 2026, decision (c)). The first op is a marked create, so every device is told the record came back and
    drops its tombstone before the record's rows arrive.

    No snapshot means no accept: the button stays closed with a reason instead of rebuilding half a record. That is a
    refusal, never a silent partial undelete.
    """
    from app.snapshot_codec import SnapshotCodecError, decode_snapshot, encode_snapshot
    fields = ("kind", "entity", "uid", "field", "old_value", "new_value", "origin_device_id", "origin_counter")
    # An edit on a deleted record carries the device's set; a create on a deleted record carries the device's create.
    if any(k not in conflict for k in fields) or conflict["kind"] not in ("set", "create"):
        raise SyncLogError("conflict is malformed or does not match its reason")
    if not all(isinstance(conflict[k], str) for k in ("entity", "uid", "field", "origin_device_id")) or (
            type(conflict["origin_counter"]) is not int or conflict["origin_counter"] < 1):
        raise SyncLogError("conflict is malformed")
    snapshot = conflict.get("record_snapshot")
    if not isinstance(snapshot, str) or not snapshot:
        raise SyncLogError("record_snapshot_missing")
    try:
        decoded = decode_snapshot(snapshot.encode("utf-8"))
    except (SnapshotCodecError, ValueError):
        raise SyncLogError("record_snapshot_malformed") from None
    if decoded.entity != conflict["entity"] or decoded.uid != conflict["uid"] or not decoded.values:
        raise SyncLogError("record_snapshot_malformed")
    identity = {"entity": conflict["entity"], "uid": conflict["uid"],
                "origin_device_id": conflict["origin_device_id"], "origin_counter": conflict["origin_counter"]}
    ops = [Op(kind="create", field="*", old_value=None, new_value=None, **identity)]
    for name, value in decoded.values.items():
        if name == conflict["field"] and conflict["kind"] == "set":
            continue   # the device's edit is applied last, from the conflict itself
        try:
            encoded = encode_snapshot(conflict["entity"], conflict["uid"], {name: value}).decode("utf-8")
        except SnapshotCodecError:
            raise SyncLogError("record_snapshot_malformed") from None
        ops.append(Op(kind="set", field=name, old_value=None, new_value=encoded, **identity))
    if conflict["kind"] == "set":
        ops.append(Op(**{k: conflict[k] for k in fields}))
    return tuple(ops)


def resolve_conflict(conflict, decision):
    """conflict: one dict from SessionOps.conflicts. Returns a tuple of Ops to apply (empty for reject).

    accept of same_field_changed -> the device's set (its new value replaces main's); accept of delete_against_edit ->
    the delete; accept of edit_on_deleted or create_on_deleted -> an explicit undelete (marked create, the record's
    values from the device's snapshot, and for an edit the edit itself last). reject -> nothing, the main value stays.
    Both undeletes need the snapshot: without it there is nothing to rebuild the record from, and accept is refused.
    "Confirm both" (finance salary with effective dates) is not implemented here.
    A malformed conflict raises SyncLogError, never KeyError or AttributeError.
    Executor note: the accepted set still carries the device's old_value while main holds another value; the executor
    must apply it as decided and must not re-flag it as a new conflict.
    """
    if decision not in (ACCEPT, REJECT):
        raise SyncLogError("decision must be accept or reject")
    if not isinstance(conflict, dict):
        raise SyncLogError("conflict must be a dict")
    reason = conflict.get("reason")
    # unique_collision is rejectable: the device's value collided with a unique field of another record, and rejecting it
    # (main's value stays) is a decision the manager can make. Accept has no rule for it and is refused below
    # (Main, 9 Dec 2026: the manager decides in the list, so every recorded reason needs at least one decision).
    if reason not in ("same_field_changed", "delete_against_edit", "edit_on_deleted", "create_on_deleted",
                      "unique_collision"):
        raise SyncLogError("unknown conflict reason")
    if decision == REJECT:
        return ()
    if reason in ("edit_on_deleted", "create_on_deleted"):
        return _undelete_ops(conflict)
    kind = _ACCEPTABLE.get(reason)
    if kind is None:
        raise SyncLogError("accepting this conflict needs a rule that does not exist yet")
    fields = ("kind", "entity", "uid", "field", "old_value", "new_value", "origin_device_id", "origin_counter")
    if any(k not in conflict for k in fields) or conflict["kind"] != kind:
        raise SyncLogError("conflict is malformed or does not match its reason")
    if not all(isinstance(conflict[k], str) for k in ("entity", "uid", "field", "origin_device_id")) or any(
            conflict[k] is not None and not isinstance(conflict[k], str) for k in ("old_value", "new_value")) or (
            type(conflict["origin_counter"]) is not int or conflict["origin_counter"] < 1):
        raise SyncLogError("conflict is malformed")
    return (Op(**{k: conflict[k] for k in fields}),)


# ---- rule 7: duplicate employee code ----------------------------------------------------------------------

_CODE = re.compile(r"^MY-(\d{4,})$")


def _number(code):
    m = _CODE.match(code) if isinstance(code, str) else None
    if not m:
        raise SyncLogError("employee code must look like MY-0001")
    return int(m.group(1))


class CodeResult(NamedTuple):
    code: str
    corrected: bool  # True when the code differs from the one the device asked for
    counter_after: int  # the real counter must be at least this; the caller advances it in the same transaction


def resolve_duplicate_code(wanted, codes_in_use, counter_last_number):
    """Rule 7. Codes compare by NUMBER, so MY-00007 and MY-0007 are the same code. A free wanted code is kept
    (written canonically, MY-NNNN at least four digits; a non-canonical spelling such as MY-00007 is therefore
    reported with corrected=True, which only means the text changed, not that the number did) and, when its number is above the counter, the counter must
    advance to it (counter_after), otherwise the allocator would later hand the same code out again. A taken code
    becomes the next number after the highest of the counter and every code in use. This function reserves nothing:
    the caller advances the real counter to counter_after in the same transaction."""
    last = _nonneg(counter_last_number, "counter_last_number")
    want = _number(wanted)
    if isinstance(codes_in_use, (str, bytes)) or not hasattr(codes_in_use, "__iter__"):
        raise SyncLogError("codes_in_use must be a collection of codes")
    taken = {_number(c) for c in codes_in_use}
    if want not in taken:
        code = f"MY-{want:04d}"
        return CodeResult(code, code != wanted, max(last, want))
    new = max([last] + list(taken)) + 1
    return CodeResult(f"MY-{new:04d}", True, new)
