"""Pairing storage + device revocation (item 6): the caller duties that
app/sync_pairing.py assigns to its caller, implemented in one place.

- issue_slot(): stores a fresh record for the slot in the caller's
  transaction. Replacing the row invalidates every older code of the slot
  (the pure module's rule), because only the newest record can ever match.
- redeem(): reads the slot row FOR UPDATE, runs the pure check_code, and
  writes the returned next record back in the SAME transaction -- without
  this, two parallel attempts bypass the failure lockout and the single
  use. On OK it creates the SyncDeviceState row (status active, the slot's
  intended role) in the same transaction: a device exists exactly when a
  pairing succeeds, never before.
- revoke_device(): the administrator's kill switch. Sets status revoked
  and stamps who/when; the executor (diff 2) refuses revoked devices at
  session open. Re-pairing a revoked device is NOT defined here: it needs
  Mo's rule (review question Q-R1), so redeem() refuses a revoked
  device_id instead of silently reactivating it. The same refusal covers an ACTIVE device (question: may an
  already-active device be paired again with a different role?); nothing about it changes silently.

``lifetime_minutes`` and ``max_failures`` stay REQUIRED arguments end to
end: neither is decided (SYNC_DESIGN section 8), so no default exists at
any layer.
"""
from __future__ import annotations

import hmac
import json
import re
from dataclasses import asdict
from datetime import datetime, timezone

from app import sync_pairing as pairing
from sqlalchemy import func, select

from app.models import SyncChangeLog, SyncDeviceState, SyncPairingSlot
from app.sync_change_log import SyncLogError


PENDING = "pending"          # redeem() result: a re-pairing waits for the administrator
ID_IN_USE = "device_id_in_use"
# Main, 9 Dec 2026, verbatim. The device id was already used by a device that pushed to main, so a device starting at
# counter 1 would replay counters main has applied: its pushes become conflict rows while the device says "applied".
ID_IN_USE_SENTENCE = "المعرّف ده مستخدم على جهاز قديم. استخدم معرّف جديد للجهاز الجديد."


class DeviceIdInUse(SyncLogError):
    """The id is spent: main holds rows from an older device under it. A replacement device needs a new id."""

    code = ID_IN_USE
    sentence = ID_IN_USE_SENTENCE
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _split(text):
    """(record fields, pending dict or None). A pending re-pairing lives inside the slot's record JSON, so no migration."""
    data = json.loads(text)
    return data, data.pop("pending", None)


def _dump(record, pending):
    data = asdict(record)
    if pending is not None:
        data["pending"] = pending
    return json.dumps(data, sort_keys=True)


def _record_from_json(text):
    try:
        data, _pending = _split(text)
        return pairing.PairingRecord(**data)
    except Exception:
        raise pairing.PairingError("stored pairing record is corrupt") from None


def issue_slot(db, *, slot, intended_role, now, lifetime_minutes, scrypt_n=2 ** 14):
    """Returns the code to SHOW on the main device. Stores only its hash."""
    if intended_role not in ("system_admin", "finance", "assistant_manager"):
        raise SyncLogError("intended_role must be one of the three account roles")
    shown, record = pairing.issue(now, lifetime_minutes=lifetime_minutes, scrypt_n=scrypt_n)
    row = db.get(SyncPairingSlot, slot, with_for_update=True)
    payload = json.dumps(asdict(record), sort_keys=True)
    if row is None:
        db.add(SyncPairingSlot(slot=slot, intended_role=intended_role,
                               record_json=payload, version=1))
    else:
        row.intended_role, row.record_json = intended_role, payload
        row.version += 1  # replacing the record invalidates all older codes
    db.flush()
    return shown


def main_counter(db, device_id):
    """The highest counter main has applied from this device id: the state row's counter, or the log's rows when the
    state row was rebuilt or restored and its counter is behind what was actually applied."""
    state_counter = db.scalar(select(SyncDeviceState.last_counter_received).where(SyncDeviceState.device_id == device_id)) or 0
    log_counter = db.scalar(select(func.max(SyncChangeLog.origin_counter)).where(
        SyncChangeLog.origin_device_id == device_id)) or 0
    return max(int(state_counter), int(log_counter))


def redeem(db, *, slot, device_id, typed, now, max_failures, credential_hash=None, device_counter=0):
    """Returns (result, device_id | None). Caller owns the transaction.

    A REVOKED device that redeems a correct code is not activated: the request is parked as pending (result PENDING,
    no device row changes, no credential released) until the administrator approves it (Mo Q19). It needs the device's
    own credential_hash (sha256 hex of a token the device made); without it the code is refused and not consumed.
    A first pairing is unchanged: code only, main makes the token."""
    row = db.get(SyncPairingSlot, slot, with_for_update=True)
    if row is None:
        pairing.burn(typed)  # same scrypt cost as a real slot
        return pairing.WRONG, None
    record = _record_from_json(row.record_json)
    old_pending = _split(row.record_json)[1]
    result, nxt = pairing.check_code(record, typed, now, max_failures=max_failures)
    # A wrong or late code from anyone who can reach the port must not wipe a parked request; only a correct code replaces it.
    row.record_json = _dump(nxt, old_pending if result != pairing.OK else None)
    row.version += 1
    db.flush()
    if result != pairing.OK:
        return result, None
    existing = db.get(SyncDeviceState, device_id, with_for_update=True)
    # Only a counter the device actually declared can be behind main. An absent one is not a claim of an empty log: the
    # re-pairing flow after a revoke sends none, and main's own record is the truth there (Main, 9 Dec 2026).
    if existing is not None and device_counter is not None and int(device_counter) < main_counter(db, device_id):
        # Refused for good, before anything is parked: SYNC_DESIGN 249-251. The code was already checked above, so a
        # wrong code never reaches this answer and the slot's lockout still counts every guess.
        raise DeviceIdInUse(device_id)
    if existing is not None:
        # Mo, 29 Nov (Q1, as relayed): the administrator picks the role at each re-pairing, when the code is issued
        # (intended_role). Mo Q18/Q19: a fingerprint shown on both screens and an approve button, for re-pairing only.
        # Writer defaults, not Mo decisions: only a REVOKED device can be re-paired (an active one is still refused, so
        # the old credential is dead first). Raising rolls the caller's transaction back, so a refused code is NOT consumed.
        if existing.status != "revoked":
            raise SyncLogError("device is already paired and active; revoke it before re-pairing")
        if not isinstance(credential_hash, str) or not _HEX64.match(credential_hash):
            raise SyncLogError("a re-pairing needs the device's own credential hash")
        pending = {"device_id": device_id, "fingerprint": pairing.fingerprint(slot, device_id, typed, credential_hash),
                   "credential_hash": credential_hash, "requested_at": now.astimezone(timezone.utc).isoformat(),
                   "expires_at": nxt.expires_at, "role": row.intended_role, "status": "pending"}
        row.record_json = _dump(nxt, pending)
        db.flush()
        return PENDING, None
    db.add(SyncDeviceState(device_id=device_id, role=row.intended_role, status="active",
                           paired_at=now.astimezone(timezone.utc)))
    db.flush()
    return result, device_id


def _pending_row(db, slot):
    row = db.get(SyncPairingSlot, slot, with_for_update=True)
    if row is None:
        return None, None, None
    data, pending = _split(row.record_json)
    return row, pairing.PairingRecord(**data), pending


def _alive(pending, now):
    return pending is not None and pending.get("status") == "pending" and \
        now.astimezone(timezone.utc) < datetime.strptime(pending["expires_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def pending_repairs(db, *, now):
    """What the administrator screen lists: parked re-pairings that are still waiting and not expired."""
    out = []
    for row in db.query(SyncPairingSlot).order_by(SyncPairingSlot.slot).all():
        _data, pending = _split(row.record_json)
        if _alive(pending, now):
            out.append({"slot": row.slot, "device_id": pending["device_id"], "role": pending["role"],
                        "fingerprint": pending["fingerprint"], "requested_at": pending["requested_at"],
                        "expires_at": pending["expires_at"]})
    return out


def approve_repair(db, *, slot, now, device_id=None):
    """Activates the parked re-pairing with the role picked at code issue and the device's own credential. The counters
    are NOT reset (see above). Returns (device_id, old_role, new_role). Raises SyncLogError when nothing waits, the request
    expired, or the device is no longer revoked. `device_id`, when given, must match the parked one."""
    row, record, pending = _pending_row(db, slot)
    if row is None or not _alive(pending, now) or (device_id is not None and pending["device_id"] != device_id):
        raise SyncLogError("no re-pairing is waiting for approval")
    state = db.get(SyncDeviceState, pending["device_id"], with_for_update=True)
    if state is None or state.status != "revoked":
        raise SyncLogError("the device is no longer revoked")
    old_role = state.role
    state.role = pending["role"]
    state.status = "active"
    state.paired_at = now.astimezone(timezone.utc)
    # The counters are NOT reset. Main keeps this device's old change-log rows 1..N (unique per device and counter), so
    # restarting at 0 would make every resend a duplicate and every new row a gap: the device would be stuck. The device
    # keeps its chain and continues at N+1; the old pull position is kept too, so the device resyncs from main on its
    # next pull. WRITER DEFAULT (not an owner decision; the sync design agent agrees, as relayed).
    # Rule (a): this is for the SAME hardware and database. New hardware pairs under a NEW device id; a replacement with an
    # empty log under the old id is refused for good. Keeping last_main_seq_acked can hide a conflict only if a replacement
    # edits before its first pull, and a device cannot edit rows it does not hold.
    # revoked_by / revoked_at are cleared: who revoked and when is kept only in the AuditLog row of the revoke.
    state.revoked_at = None
    state.revoked_by = None
    state.credential_hash = pending["credential_hash"]
    state.credential_issued_at = now.astimezone(timezone.utc)
    row.record_json = _dump(record, {**pending, "status": "approved"})
    row.version += 1
    db.flush()
    return pending["device_id"], old_role, pending["role"]


def reject_repair(db, *, slot, now, device_id=None):
    """The administrator says no. The code is already used up, nothing activates, and the device sees the generic refusal."""
    row, record, pending = _pending_row(db, slot)
    if row is None or not _alive(pending, now) or (device_id is not None and pending["device_id"] != device_id):
        raise SyncLogError("no re-pairing is waiting for approval")
    row.record_json = _dump(record, {**pending, "status": "rejected"})
    row.version += 1
    db.flush()
    return pending["device_id"]


def repair_status(db, *, slot, device_id, credential_hash, now):
    """For the device that is waiting: 'pending', 'approved', or None (one answer for every other case, so the answer
    says nothing about why). The device proves itself with the token whose hash it sent."""
    row = db.get(SyncPairingSlot, slot)
    if row is None or not isinstance(credential_hash, str):
        return None
    _data, pending = _split(row.record_json)
    if pending is None or pending["device_id"] != device_id or \
            not hmac.compare_digest(pending["credential_hash"], credential_hash):
        return None
    if pending["status"] == "approved":
        state = db.get(SyncDeviceState, device_id)
        ok = state is not None and state.status == "active" and state.credential_hash is not None and \
            hmac.compare_digest(state.credential_hash, credential_hash)
        return "approved" if ok else None
    return "pending" if _alive(pending, now) else None


def revoke_device(db, *, device_id, revoked_by, now):
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise SyncLogError("now must be a timezone-aware datetime from the main device clock")
    if not isinstance(revoked_by, str) or not revoked_by:
        raise SyncLogError("revoked_by must name the administrator")
    state = db.get(SyncDeviceState, device_id, with_for_update=True)
    if state is None:
        raise SyncLogError("device does not exist")
    if state.status == "revoked":
        return state  # idempotent: the first revoked_by and revoked_at stay
    state.status = "revoked"
    state.revoked_by = revoked_by
    state.revoked_at = now.astimezone(timezone.utc)
    db.flush()
    return state
