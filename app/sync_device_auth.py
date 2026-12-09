"""Device credential for sync (stage 3). Writer default design, not a Mo decision.

- Pairing: redeem_with_credential() runs the existing one-time-code redeem and, in the SAME transaction, gives the
  new device a random token. Only the sha256 of the token is stored. The token is returned once.
- Every later sync request sends the device id and the token. authenticate() compares in constant time and refuses
  a revoked device, an unknown device and a device without a credential, all with the same answer (None).
- No expiry: revocation is the kill switch (revoke_with_credential clears the hash too).
- Transport security (TLS) is not decided. Test on localhost only until it is.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import timezone

from app import sync_pairing_store as store
from app.models import SyncDeviceState
from app.sync_change_log import SyncLogError

DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SLOT_RE = DEVICE_ID_RE
_DUMMY = hashlib.sha256(b"no-such-device").hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def check_device_id(device_id, *, reserved=()):
    if not isinstance(device_id, str) or not DEVICE_ID_RE.match(device_id):
        raise SyncLogError("device id must be 1 to 64 letters, digits, dot, dash or underscore")
    if device_id in reserved:
        raise SyncLogError("device id is reserved")  # e.g. "main": the main device's own journal name


def redeem_with_credential(db, *, slot, device_id, typed, now, max_failures, reserved=(), credential_hash=None,
                           device_counter=0):
    """Returns (result, token | None). Caller commits. A non-ok result still must be committed (failure count)."""
    check_device_id(device_id, reserved=reserved)
    result, dev = store.redeem(db, slot=slot, device_id=device_id, typed=typed, now=now, max_failures=max_failures,
                              credential_hash=credential_hash, device_counter=device_counter)
    if dev is None:
        return result, None
    token = secrets.token_urlsafe(32)
    state = db.get(SyncDeviceState, device_id)
    state.credential_hash = hash_token(token)
    state.credential_issued_at = now.astimezone(timezone.utc)
    db.flush()
    return result, token


def authenticate(db, device_id, token):
    """The active SyncDeviceState for this device and token, else None (one answer for every failure)."""
    if not isinstance(device_id, str) or not isinstance(token, str) or not token or len(token) > 200:
        return None
    state = db.get(SyncDeviceState, device_id) if DEVICE_ID_RE.match(device_id) else None
    stored = state.credential_hash if state is not None and state.credential_hash else _DUMMY
    ok = hmac.compare_digest(stored, hash_token(token))
    if state is None or not state.credential_hash or not ok or state.status != "active":
        return None
    return state


def revoke_with_credential(db, *, device_id, revoked_by, now):
    state = store.revoke_device(db, device_id=device_id, revoked_by=revoked_by, now=now)
    state.credential_hash = None
    db.flush()
    return state
