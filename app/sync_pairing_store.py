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

import json
from dataclasses import asdict
from datetime import datetime, timezone

from app import sync_pairing as pairing
from app.models import SyncDeviceState, SyncPairingSlot
from app.sync_change_log import SyncLogError


def _record_from_json(text):
    try:
        data = json.loads(text)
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


def redeem(db, *, slot, device_id, typed, now, max_failures):
    """Returns (result, device_id | None). Caller owns the transaction."""
    row = db.get(SyncPairingSlot, slot, with_for_update=True)
    if row is None:
        pairing.burn(typed)  # same scrypt cost as a real slot
        return pairing.WRONG, None
    record = _record_from_json(row.record_json)
    result, nxt = pairing.check_code(record, typed, now, max_failures=max_failures)
    row.record_json = json.dumps(asdict(nxt), sort_keys=True)
    row.version += 1
    db.flush()
    if result != pairing.OK:
        return result, None
    if db.get(SyncDeviceState, device_id) is not None:
        # Proposal, not an owner decision: an existing device (active or revoked) is never re-paired and its role is
        # never changed here. Raising rolls the caller's transaction back, so the code is NOT consumed.
        raise SyncLogError("device is already paired; re-pairing needs an administrator rule")
    db.add(SyncDeviceState(device_id=device_id, role=row.intended_role, status="active",
                           paired_at=now.astimezone(timezone.utc)))
    db.flush()
    return result, device_id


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
