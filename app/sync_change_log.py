"""Append-only field change log for sync (part 1a of the sync core). No network, no apply, no screen.

What this module does:
- record_change(): write one field-level change inside the CALLER's transaction (never commits). Each
  device keeps its own counter and a hash chain over canonical rows, so a missing, reordered or edited
  row is detectable (verify_rows / verify_chain).
- stamp_main_seq(): on the main device only, number accepted rows once (NULL -> number, never changed).
- export_changes(): the UNFILTERED rows after a main_seq, in the shape app/sync_device_export.py expects.
  The export carries the NEW value only. old_value stays in the log for the audit trail and is never
  exported, so a value a role may not see cannot leak through the "old" side of a change.

Rules fixed here (SYNC_DESIGN section 3):
- local_time is a canonical UTC string, fixed width, microseconds: 2026-11-27T21:30:00.000000Z.
- Values are stored as snapshot_codec text (typed, canonical), never raw Python reprs.
- A parent reference is logged under the name <x>_uid with the parent's uid as the value, never an
  integer id. branch_id is refused until branches have a uid (open item in SYNC_DESIGN).
- Rows other than 'set' are markers with field '*': 'create' (a record was created, its fields follow as
  'set' rows) and 'delete'. export_changes returns them with op; app/sync_device_export.py drops
  field '*' today, so deletes do not reach devices until the apply part (1b) handles markers.
- A role's right to READ a field is not a right to EDIT it; this log checks only that the field exists
  for the entity (administrator column set). Edit rights are checked by the applier (part 1b).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select, text

from app.models import SyncChangeLog
from app.snapshot_codec import SnapshotCodecError, decode_snapshot, encode_snapshot
from app.sync_uid import ENTITIES, NOT_SYNCED, OUT_OF_SCOPE_REFS, PARENT_REFS
from app.sync_uid_mixin import SyncUidError, canonical_uid
from app.sync_visibility import ROLE_ADMIN, visible_columns

GENESIS_HASH = "0" * 64
MARKER_FIELD = "*"
OPS = ("set", "create", "delete")


class SyncLogError(ValueError):
    """Controlled rejection; messages never echo a supplied value."""


class ChainBroken(SyncLogError):
    pass


def canonical_time(value: datetime) -> str:
    """Fixed-width UTC string for an aware datetime. A naive datetime is refused, never guessed."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise SyncLogError("local time must be a timezone-aware datetime")
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def row_hash(prev_hash, device_id, counter, op, entity, uid, field, old_value, new_value, local_time, restore_epoch):
    payload = json.dumps([prev_hash, device_id, counter, op, entity, uid, field, old_value, new_value,
                          local_time, restore_epoch or ""], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _check_field(entity, field):
    if not isinstance(field, str) or not field:
        raise SyncLogError("field must be a non-empty string")
    column = field[:-4] + "_id" if field.endswith("_uid") else field
    if column in OUT_OF_SCOPE_REFS.get(entity, {}):
        raise SyncLogError("reference has no uid yet")
    refs = PARENT_REFS.get(entity, {})
    # A reference travels as <x>_uid, never as the raw integer <x>_id, and only for a real reference column.
    if field.endswith("_uid") and column not in refs or field in refs:
        raise SyncLogError("field is not a loggable column of this entity")
    if field in ("id", "sync_uid") or column in NOT_SYNCED.get(entity, ()) \
            or column not in visible_columns(entity, ROLE_ADMIN):
        raise SyncLogError("field is not a loggable column of this entity")


def field_is_syncable(entity, field):
    """True when a device row may name this field of this entity (the same rule record_change applies)."""
    try:
        _check_field(entity, field)
    except SyncLogError:
        return False
    return True


def _encode(entity, uid, field, value):
    if value is None:
        return None
    try:
        return encode_snapshot(entity, uid, {field: value}).decode("utf-8")
    except SnapshotCodecError:
        raise SyncLogError("value cannot be encoded") from None


def _lock_device(db, device_id):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": "sync_change_log:" + device_id})


def record_change(db, *, device_id, entity, uid, field=MARKER_FIELD, old=None, new=None, op="set",
                  local_time=None, restore_epoch=None):
    """Append one change for this device inside the caller's transaction. Returns the new log row."""
    if not isinstance(device_id, str) or not 1 <= len(device_id) <= 64:
        raise SyncLogError("device id must be 1 to 64 characters")
    if op not in OPS:
        raise SyncLogError("unknown operation")
    if entity not in ENTITIES:
        raise SyncLogError("entity is not replicated")
    try:
        canonical_uid(uid)
    except SyncUidError:
        raise SyncLogError("uid must be a canonical uid") from None
    if op == "set":
        _check_field(entity, field)
        old_text, new_text = _encode(entity, uid, field, old), _encode(entity, uid, field, new)
    else:
        if field != MARKER_FIELD or old is not None or new is not None:
            raise SyncLogError("create and delete markers carry no field or value")
        old_text = new_text = None
    when = canonical_time(local_time if local_time is not None else datetime.now(timezone.utc))
    _lock_device(db, device_id)
    last = db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == device_id)
                      .order_by(SyncChangeLog.origin_counter.desc()).limit(1)).first()
    counter = 1 if last is None else last.origin_counter + 1
    prev = GENESIS_HASH if last is None else last.row_hash
    row = SyncChangeLog(origin_device_id=device_id, origin_counter=counter, restore_epoch=restore_epoch, op=op,
                        entity=entity, uid=uid, field=field, old_value=old_text, new_value=new_text,
                        local_time=when, prev_hash=prev,
                        row_hash=row_hash(prev, device_id, counter, op, entity, uid, field, old_text, new_text, when, restore_epoch))
    db.add(row)
    db.flush()
    return row


def import_consumed(db, row, *, device_id):
    """Main device only: copy ONE device row into the main log with its ORIGINAL counter, hashes and time.

    record_change() cannot do this: it mints a new counter for the device on this database. This keeps the
    device's own chain intact (SYNC_DESIGN section 9). The row must be exactly the next link: counter = last + 1
    and prev_hash = the last row's hash (or the genesis hash for counter 1), and its hash must recompute from its
    own fields. Anything else raises ChainBroken and nothing is written. The new row has no main_seq: stamping is
    a separate decision (a conflicted row must not reach other devices before an administrator accepts it).
    Runs in the caller's transaction and never commits. Returns the new log row.
    """
    def g(key):
        return row.get(key) if isinstance(row, dict) else getattr(row, key, None)

    if not isinstance(device_id, str) or not 1 <= len(device_id) <= 64:
        raise SyncLogError("device id must be 1 to 64 characters")
    if g("origin_device_id") != device_id:
        raise SyncLogError("row belongs to another device")
    op, entity, uid, field = g("op"), g("entity"), g("uid"), g("field")
    if op not in OPS:
        raise SyncLogError("unknown operation")
    if entity not in ENTITIES:
        raise SyncLogError("entity is not replicated")
    try:
        canonical_uid(uid)
    except SyncUidError:
        raise SyncLogError("uid must be a canonical uid") from None
    if op == "set":
        _check_field(entity, field)
    elif field != MARKER_FIELD or g("old_value") is not None or g("new_value") is not None:
        raise SyncLogError("create and delete markers carry no field or value")
    counter = g("origin_counter")
    if type(counter) is not int or counter < 1:
        raise SyncLogError("counter must be a positive integer")
    _lock_device(db, device_id)
    last = db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == device_id)
                      .order_by(SyncChangeLog.origin_counter.desc()).limit(1)).first()
    want_counter = 1 if last is None else last.origin_counter + 1
    want_prev = GENESIS_HASH if last is None else last.row_hash
    if counter != want_counter or g("prev_hash") != want_prev:
        raise ChainBroken("counter gap or broken link")
    when = g("local_time")
    if not isinstance(when, str) or len(when) > 27:
        raise SyncLogError("local_time must be the canonical time text")
    want_hash = row_hash(want_prev, device_id, counter, op, entity, uid, field, g("old_value"), g("new_value"),
                         when, g("restore_epoch"))
    if g("row_hash") != want_hash:
        raise ChainBroken("row content does not match its hash")
    new = SyncChangeLog(origin_device_id=device_id, origin_counter=counter, restore_epoch=g("restore_epoch"), op=op,
                        entity=entity, uid=uid, field=field, old_value=g("old_value"), new_value=g("new_value"),
                        local_time=when, prev_hash=want_prev, row_hash=want_hash)
    db.add(new)
    db.flush()
    return new


def verify_rows(rows):
    """rows: one device's rows ordered by counter. Raises ChainBroken on a gap, reorder or edited row."""
    prev, expected = GENESIS_HASH, 1
    for r in rows:
        if r.origin_counter != expected or r.prev_hash != prev:
            raise ChainBroken("counter gap or broken link")
        want = row_hash(prev, r.origin_device_id, r.origin_counter, r.op, r.entity, r.uid, r.field,
                        r.old_value, r.new_value, r.local_time, r.restore_epoch)
        if r.row_hash != want:
            raise ChainBroken("row content does not match its hash")
        prev, expected = r.row_hash, expected + 1
    return expected - 1


def verify_chain(db, device_id):
    rows = db.scalars(select(SyncChangeLog).where(SyncChangeLog.origin_device_id == device_id)
                      .order_by(SyncChangeLog.origin_counter)).all()
    return verify_rows(rows)


def stamp_main_seq(db, rows):
    """Main device only: give each unstamped row the next main_seq, in the order given. Idempotent."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('sync_change_log:main_seq'))"))
    top = db.execute(select(SyncChangeLog.main_seq).where(SyncChangeLog.main_seq.is_not(None))
                     .order_by(SyncChangeLog.main_seq.desc()).limit(1)).scalar() or 0
    for r in rows:
        if r.main_seq is None:
            top += 1
            r.main_seq = top
    db.flush()
    return top


def export_changes(db, since_main_seq=0, limit=None):
    """Unfiltered accepted rows with main_seq > since, oldest first. New value only, never old_value.

    limit (optional, default None = all) caps the batch: the first rows by main_seq."""
    if type(since_main_seq) is not int or since_main_seq < 0:
        raise SyncLogError("since must be a non-negative integer")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise SyncLogError("limit must be a positive integer")
    query = select(SyncChangeLog).where(SyncChangeLog.main_seq > since_main_seq).order_by(SyncChangeLog.main_seq)
    if limit is not None:
        query = query.limit(limit)
    rows = db.scalars(query).all()
    return [{"entity": r.entity, "uid": r.uid, "field": r.field, "op": r.op, "value": r.new_value,
             "main_seq": r.main_seq, "origin_device_id": r.origin_device_id,
             "origin_counter": r.origin_counter, "restore_epoch": r.restore_epoch} for r in rows]


def value_of(change_value, entity, uid, field):
    """Decode an exported value text back to its typed value; refuses a mismatched entity, uid or field."""
    if change_value is None:
        return None
    snap = decode_snapshot(change_value.encode("utf-8"))
    if snap.entity != entity or snap.uid != uid or set(snap.values) != {field}:
        raise SyncLogError("value text does not match its change")
    return snap.values[field]
