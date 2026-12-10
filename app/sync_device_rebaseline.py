"""Device side of sync: rebaseline after main was restored from a backup (rule 9). Writer default, not a Mo decision: edits a
refused device carried are discarded and the administrator re-enters them by hand.

Service code only: no screen, no migration. The device log is append-only (database triggers), so the device can never
delete or skip a row of its own. Instinct also wants every device row in order, so a device holding a row main does not
have can never continue under its id. That settles the contract (writer default, see docs/SYNC_DESIGN.md "Rebaseline
after a restore"):

- Instinct answers POST /sync/rebaseline with its restore epoch, the highest counter it holds for this device and the hash
  of that row (app/sync_rebaseline_routes.py).
- The device compares that with its own log. Only when the device holds NOTHING main lacks (its highest counter equals
  main's, and the row at that counter has the same hash) does it adopt main's epoch and counter and start its pull from
  zero again (a set of an already-applied value is idempotent). Nothing is deleted.
- Otherwise the device cannot continue under this id. It changes nothing and reports the rows main lacks, by name only
  (entity, record uid, field, counter: never a value) for the administrator to re-enter by hand. Recovery is a NEW
  device id: the administrator issues a new pairing code, and the device is provisioned from a copy of main's backup.
  Not built: the data on that device is NOT rolled back by this module, so its screens may still show the discarded edits.
- If nothing points to a restore (same epoch, counter not ahead of main) nothing changes: `not_needed`.
"""
from __future__ import annotations

import re
import urllib.error
from dataclasses import dataclass

from sqlalchemy import select

from app.models import SyncChangeLog
from app.sync_device_client import (NETWORK, PROTOCOL_VERSION, REFUSED, UNAUTHORIZED, DeviceState, _auth)

REBASELINED, NOT_NEEDED, NEEDS_NEW_IDENTITY = "rebaselined", "not_needed", "needs_new_identity"
MAX_LISTED = 200
_HASH = re.compile(r"^[0-9a-f]{64}$")
_EPOCH = re.compile(r"^\d{1,18}-[0-9a-f]{1,32}$")


@dataclass(frozen=True)
class RebaseResult:
    kind: str
    reason: str | None = None
    known_counter: int | None = None
    discarded: tuple = ()          # names only: (entity, uid, field, counter)
    discarded_count: int = 0


def _understand(status, answer):
    """the answer, or None when it is not exactly the expected shape."""
    if status != 200 or not isinstance(answer, dict) or type(answer.get("protocol_version")) is not int or answer.get("protocol_version") != PROTOCOL_VERSION:
        return None
    epoch, known, tail = answer.get("main_epoch"), answer.get("known_counter"), answer.get("tail_hash")
    if epoch is not None and not (isinstance(epoch, str) and _EPOCH.match(epoch)):
        return None
    if type(known) is not int or known < 0:
        return None
    if (known == 0) != (tail is None) or (tail is not None and not (isinstance(tail, str) and _HASH.match(tail))):
        return None
    return epoch, known, tail


def rebaseline_once(transport, session_factory, state: DeviceState) -> RebaseResult:
    """Ask main, compare with the local log, adopt or report. Changes `state` only on `rebaselined`."""
    try:
        status, answer = transport("POST", "/sync/rebaseline", headers=_auth(state))
    except (OSError, urllib.error.URLError):
        return RebaseResult(NETWORK, "network_error")
    if status == 401:
        return RebaseResult(UNAUTHORIZED, "unauthorized")
    seen = _understand(status, answer)
    if seen is None:
        return RebaseResult(REFUSED, "answer_not_understood")
    epoch, known, tail = seen
    restored = (epoch or None) != (state.main_epoch or None) or state.last_synced_counter > known
    if not restored:
        return RebaseResult(NOT_NEEDED, None, known)
    with session_factory() as db:
        rows = db.execute(select(SyncChangeLog.origin_counter, SyncChangeLog.row_hash, SyncChangeLog.entity,
                                 SyncChangeLog.uid, SyncChangeLog.field).where(
            SyncChangeLog.origin_device_id == state.device_id).order_by(SyncChangeLog.origin_counter)).all()
        db.rollback()
    top = rows[-1][0] if rows else 0
    if top < known:
        return RebaseResult(NEEDS_NEW_IDENTITY, "main_holds_more_than_device", known)
    if known > 0:
        at_known = next((r[1] for r in rows if r[0] == known), None)
        if at_known != tail:
            return RebaseResult(NEEDS_NEW_IDENTITY, "history_differs", known)
    extra = [r for r in rows if r[0] > known]
    if extra:
        listed = tuple((r[2], r[3], r[4], r[0]) for r in extra[:MAX_LISTED])
        return RebaseResult(NEEDS_NEW_IDENTITY, "device_has_edits_main_lacks", known, listed, len(extra))
    state.main_epoch = epoch
    state.last_synced_counter = known
    state.last_main_seq = 0
    state.last_push_kind = state.last_push_reason = None
    return RebaseResult(REBASELINED, None, known)
