"""Device side of sync, part P2 (build order item 5): pull rows from main and apply them to the local database.

Service code only: no screen, no route, no migration. Builds on app/sync_device_client.py (state, transport, results).

Rules kept here (writer defaults unless marked):
- One pulled page is applied in ONE local transaction, in a FRESH session made for that page: every row or none. A fresh
  session means a caller's unflushed or uncommitted edits are neither committed by the page nor lost when it is refused. A refusal or a crash (injected fault) rolls the
  page back and leaves `state.last_main_seq` where it was, so the same page is fetched again (rule 6).
- Pages are independent: a later page failing does not undo an earlier page that committed. Each page moves the checkpoint,
  and a set of an already-applied value is idempotent, so a retry is safe.
- Applied values are NOT journaled on this device (the journal hook is suppressed for the page). Otherwise the device would
  push main's own values back to main as if it had edited them.
- Main's values win on this device. A local edit not yet pushed to the same field is overwritten here; main decides at the
  next push whether that edit is a conflict (design rules 3 and 4). A device should push before it pulls.
- A record whose insert the LOCAL database refuses (main's default leave types carry the same `code` as the ones this
  device made for itself before pairing) is isolated once and its remaining field rows are dropped with it: the page
  commits, the record is named as one pending conflict, and the counter moves past it. Without that, the first refused
  insert dropped the half-built record and the next field row for the same uid opened a new half-built record that could
  never complete, so the last page always ended `new_record_incomplete` and the device never applied anything again
  (Main, 9 Dec 2026: first pull after pairing refused with 0 rows, every pull after it the same).
- A record this device already has under a different uid, with the same natural key main uses (leave_types.code), is
  replaced by main's record: the row this app made for itself is removed and main's is inserted with main's uid, so one
  row per code and main's references resolve. The uid is write-once (guard and trigger), so it cannot be adopted in
  place. When something local still points at the row, the database refuses the delete, the record is named once in the
  audit, and the page continues (Main, 9 Dec 2026).
- A row for a record this device does not have creates it (Mo, 30 Nov 2026, Q-A option 1: new employees reach devices on
  every sync). The record is built from the field rows main sent, and inserted once its required columns are all there
  (employees: code, full name, department, hire date; the columns this role may not read get the same never-real
  placeholders main uses: position "-", salary 0, hours 8). Nothing is inserted half-built and no hidden value is
  invented. A record whose fields run over the end of a page is left for the next page: the checkpoint stops just
  before its first row, so those rows are fetched again (a set is idempotent). A record that never gets its required
  columns refuses the page (`new_record_incomplete`); a page too small to hold one whole record refuses with
  `record_split_across_pages`. Same security rules as before: main already filtered what this role may read.
- Nothing here reads or writes a salary rule: main already filters what this role may read, and the device stores what main sent.
"""
from __future__ import annotations

import logging
import urllib.error
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

from app.sync_apply_writer import (EMPLOYEE_REQUIRED_FROM_DEVICE, PLACEHOLDER_HOURS, PLACEHOLDER_POSITION,
                                   PLACEHOLDER_SALARY, OpRefused, _check_type, _column_name, _find, _model,
                                   _required_columns)
from app.sync_change_log import SyncLogError, field_is_syncable, value_of
from app.sync_device_client import (APPLIED, BLOCKED, NETWORK, PROTOCOL_VERSION, REFUSED, UNAUTHORIZED, DeviceState,
                                    _auth)
from app.models import SyncDeviceTombstone
from app.sync_journal_hook import SUPPRESS_KEY
from app.sync_uid import ENTITIES, UnknownParent, uids_to_refs
from app.sync_uid_mixin import canonical_uid

log = logging.getLogger(__name__)

# Reference data this app can make on both sides with the same natural key main uses: the six default leave types (code)
# and the eight standard departments scripts/seed_departments.py writes (name, unique). A device that has them under its
# own uids would otherwise collide on every first pairing, so the row it made for itself is replaced by main's record and
# main's uid is the one that survives (Main, 9 Dec 2026).
# NOT here on purpose: employees. Two devices that each typed employees before pairing hold real, conflicting records, not
# two copies of the same reference row; merging them automatically would show a person twice or change a code with a
# salary and leave history behind it. That decision stays with a person, and a secondary device must not create employees
# before it is paired (docs/WINDOWS_INSTALL.md). leave_records and salary_change_notices have no natural key at all.
_NATURAL_KEY = {"leave_types": "code", "departments": "name"}

DEFAULT_LIMIT = 500
MAX_PAGES = 100   # writer default: one pull_once never loops forever


@dataclass(frozen=True)
class PullResult:
    kind: str
    reason: str | None = None
    rows_applied: int = 0
    pages: int = 0


class _Refused(Exception):
    def __init__(self, reason, *, sides=None):
        super().__init__(reason)
        self.reason = reason
        self.sides = sides   # (field, local value, local uid, main value) when a local duplicate blocked the delete


def _references_to(table):
    """Every (table, column) in this database that points at `table`, from the metadata, not a hand-kept list."""
    out = []
    for other in table.metadata.tables.values():
        for fk in other.foreign_keys:
            if fk.column.table is table:
                out.append((other, fk.parent.name))
    return out


def _ready(entity, values):
    """True when the collected fields can make a whole record: the same check _build_pending makes before inserting."""
    model = _model(entity)
    if entity == "employees":
        return EMPLOYEE_REQUIRED_FROM_DEVICE <= set(values)
    return _required_columns(model) <= set(values)


def _adopt_local_reference(db, entity, uid, values):
    """Main and this device mean the same reference row: give main's record the place of the row this device made.

    In ONE savepoint (the row's own): insert main's record, move every local reference onto it, delete the local row,
    and count the references before and after - a table that pointed at the local row must point at main's row the same
    number of times, and nothing may point at the local row afterwards. Any failure rolls the whole thing back and the
    caller names a conflict instead. The uid guard is untouched: this never changes a sync_uid, it replaces a row (Main,
    9 Dec 2026, decision (ب): one path for reference data only).
    """
    column = _NATURAL_KEY.get(entity)
    if column is None or values.get(column) is None:
        return None
    model = _model(entity)
    if db.scalar(select(model.id).where(model.sync_uid == uid)) is not None:
        return None     # another local row already carries main's uid: two rows for one record, a person decides
    local = db.scalar(select(model).where(getattr(model, column) == values[column], model.sync_uid != uid))
    if local is None:
        return None
    table, local_id = model.__table__, local.id
    # The unique constraint on the natural key does not allow two rows with the same value at once, so the local row
    # gives up its value inside this savepoint and gets it back if anything below fails.
    setattr(local, column, "~adopt-" + str(uuid.uuid4())[:30])
    db.flush()
    references = _references_to(table)
    before = {other.name: db.scalar(select(func.count()).select_from(other).where(other.c[col] == local_id))
              for other, col in references}
    new = model(sync_uid=uid, **values)
    db.add(new)
    db.flush()
    after = {}
    for other, col in references:
        if before[other.name]:
            db.execute(other.update().where(other.c[col] == local_id).values({col: new.id}))
        after[other.name] = db.scalar(select(func.count()).select_from(other).where(other.c[col] == new.id))
    db.delete(local)
    db.flush()
    left = {other.name: db.scalar(select(func.count()).select_from(other).where(other.c[col] == local_id))
            for other, col in references}
    if any(left.values()) or any(after[name] != count for name, count in before.items()):
        # The counts above are the proof, not an assumption: if a table pointed at the local row and does not point at
        # main's row the same number of times, the whole savepoint is undone and the record is named as a conflict.
        raise _Refused("reference_adoption_incomplete",
                       sides=(column, values[column], local.sync_uid, values[column]))
    return new


def _adoption_sides(db, entity, values):
    """(field, device value, device uid, main value) for the local row that holds this natural key, or None.

    Read inside the row's savepoint, so it is the device's own value as it was before anything moved. A conflict row
    without values leaves the manager deciding blind (Main, 9 Dec 2026).
    """
    column = _NATURAL_KEY.get(entity)
    if column is None or values.get(column) is None:
        return None
    model = _model(entity)
    local = db.scalar(select(model).where(getattr(model, column) == values[column]))
    if local is None:
        return None
    return (column, getattr(local, column), local.sync_uid, values[column])


def _unknown_record(db, key):
    """True when this device has no row for the pulled record yet, so any database refusal on it is an insert refusal."""
    if not isinstance(key, tuple) or len(key) != 2:
        return False
    entity, uid = key
    if not isinstance(entity, str) or entity not in ENTITIES or not isinstance(uid, str):
        return False
    try:
        return _find(db, entity, uid) is None
    except Exception:
        return False


def _build_pending(db, entity, uid, values):
    """Insert a new record once its required columns are present. Returns True when inserted.

    A uid main deleted stays deleted on this device: the tombstone wins over any row that would rebuild it, so a
    record deleted on main cannot come back from a stale row on another device (Mo, 5 Dec 2026 (50)).
    """
    if db.scalar(select(SyncDeviceTombstone.id).where(SyncDeviceTombstone.entity == entity,
                                                      SyncDeviceTombstone.uid == uid)) is not None:
        raise _Refused("record_deleted_on_main")
    model = _model(entity)
    if entity == "employees":
        if not EMPLOYEE_REQUIRED_FROM_DEVICE <= set(values):
            return False
        values = {"position": PLACEHOLDER_POSITION, "basic_salary": PLACEHOLDER_SALARY,
                  "daily_hours": PLACEHOLDER_HOURS, **values}
    elif not _required_columns(model) <= set(values):
        return False
    db.add(model(sync_uid=uid, **values))
    db.flush()
    return True


def _audit_main_overwrite(db, state, entity, uid, column, old, new):
    """Record a reference value main changed on a row this device already had, with both values.

    Main is the reference for reference data, so the value is written; it must not happen without a trace the manager can
    see (Main, 9 Dec 2026).
    """
    from app.models import AuditLog
    import json
    db.add(AuditLog(actor="sync", action="sync_pull_main_value_overwrote_device", entity_type=entity[:80],
                    entity_id=uid[:80],
                    new_value=json.dumps({"field": column, "device_old_value": None if old is None else str(old),
                                          "main_value": None if new is None else str(new),
                                          "device": getattr(state, "device_id", None)}, sort_keys=True),
                    reason="main_is_reference"))


def _apply_marker(db, entity, uid, op, row):
    """Apply a create or delete marker: the row that says a record is new, or that main deleted it.

    Delete: the record goes from this device, and a tombstone stays behind so a later row for the same uid cannot
    rebuild it. A delete for a record this device never had is still a no-op that leaves a tombstone, because the
    record was deleted on main and must not arrive later (Mo, 5 Dec 2026 (50)).

    Create: nothing to do here; the record's own set rows carry the values. The marker is what tells this device the
    record is new, which matters after an undelete (a deleted record coming back).
    """
    canonical_uid(uid)
    if op == "create":
        # A record coming back (an accepted undelete on main) is the one case where this device must forget that the
        # record was deleted: the tombstone goes before the record's rows arrive, otherwise they would be refused as
        # rows for a deleted record and the record would never reappear here (Main, 9 Dec 2026, decision (ج)).
        db.execute(delete(SyncDeviceTombstone).where(SyncDeviceTombstone.entity == entity,
                                                     SyncDeviceTombstone.uid == uid))
        return False
    obj = _find(db, entity, uid)
    if obj is not None:
        db.delete(obj)
        db.flush()
    known = db.scalar(select(SyncDeviceTombstone.id).where(SyncDeviceTombstone.entity == entity,
                                                           SyncDeviceTombstone.uid == uid))
    if known is None:
        seq = row.get("main_seq")
        db.add(SyncDeviceTombstone(entity=entity, uid=uid, deleted_main_seq=seq if type(seq) is int else None))
        db.flush()
    return False


def _apply_row(db, row, pending=None, state=None):
    """Apply one pulled row. Returns True when the row belonged to a record this device does not have yet (it went into
    `pending`, or the insert just happened), False when it set a field on a record this device already holds."""
    if not isinstance(row, dict):
        raise _Refused("row_not_acceptable")
    entity, uid, field, op = row.get("entity"), row.get("uid"), row.get("field"), row.get("op", "set")   # older answers carry no op key
    counter = row.get("origin_counter") if type(row.get("origin_counter")) is int else 0
    if entity not in ENTITIES:
        raise _Refused("unsupported_row")
    if field == "*" or op != "set":
        # A marker (op create/delete, field "*") carries no value, so there is no column for the column rule to judge.
        if field != "*" or op not in ("create", "delete"):
            raise _Refused("unsupported_row")
        return _apply_marker(db, entity, uid, op, row)
    if not isinstance(field, str):
        raise _Refused("unsupported_row")
    try:
        canonical_uid(uid)
        if not field_is_syncable(entity, field):
            raise _Refused("field_not_synced")
        value = value_of(row.get("value"), entity, uid, field)
    except _Refused:
        raise
    except (SyncLogError, ValueError, TypeError):
        raise _Refused("value_not_decodable") from None
    key = (entity, uid)
    obj = None if pending is not None and key in pending else _find(db, entity, uid)
    if obj is None and pending is None:
        raise _Refused("record_not_found")
    column = _column_name(field)
    try:
        if field.endswith("_uid"):
            value = uids_to_refs(db, entity, {field: value})[column]
        else:
            _check_type(_model(entity), column, value, counter)
    except OpRefused as exc:
        raise _Refused(exc.reason) from None
    except UnknownParent:
        raise _Refused("parent_not_found") from None
    if obj is not None and _NATURAL_KEY.get(entity) == column and getattr(obj, column) != value:
        # The same name (or code) already belongs to another row on this device: main's record cannot take the value
        # without overwriting a record the hotel made, and the database would refuse the update as a bare error. Name
        # both sides instead, so a person decides (Main, 9 Dec 2026: anything that cannot be fixed automatically must be
        # named and shown).
        model = _model(entity)
        holder = db.scalar(select(model).where(getattr(model, column) == value, model.id != obj.id))
        if holder is not None:
            raise _Refused("local_duplicate_in_use",
                           sides=(column, getattr(holder, column), holder.sync_uid, value))
        # No other row holds it: main renames this device's row. Main is the reference, so the value is written, and the
        # overwrite is recorded with both values instead of happening silently (Main, 9 Dec 2026).
        _audit_main_overwrite(db, state, entity, uid, column, getattr(obj, column), value)
    if obj is None:   # a record this device does not have yet: collect its fields, insert when complete
        entry = pending.setdefault(key, {"values": {}, "seqs": []})
        entry["values"][column] = value
        seq = row.get("main_seq")
        entry["seqs"].append(seq if type(seq) is int else None)
        adopted = None
        if _ready(entity, entry["values"]):
            # Read both sides before anything moves: after a failed move the local row carries a placeholder, and a
            # conflict row built from that value would be useless to the manager.
            sides = _adoption_sides(db, entity, entry["values"])
            try:
                adopted = _adopt_local_reference(db, entity, uid, entry["values"])
            except _Refused:
                raise
            except Exception:
                # The row's own savepoint is undone by the caller, so the device's row and every reference to it are
                # exactly as they were before this page. The record is named as a conflict instead of the failure
                # escaping and refusing the whole page for good (Main, 9 Dec 2026).
                log.warning("reference adoption failed for %s %s", entity, uid, exc_info=True)
                raise _Refused("reference_adoption_incomplete", sides=sides) from None
        if adopted is not None:
            del pending[key]
            return False
        if _build_pending(db, entity, uid, entry["values"]):
            del pending[key]
        return True
    setattr(obj, column, value)
    db.flush()
    return False


_MISSING = object()


def _forget_row(db, row, pending, before_new):
    """Undo the ORM's memory of a row whose savepoint was rolled back: a record it added must not be flushed again, and
    attributes it changed must be reloaded rather than kept."""
    if isinstance(row, dict):
        pending.pop((row.get("entity"), row.get("uid")), None)
    for obj in list(db.new):
        if id(obj) not in before_new:
            db.expunge(obj)
    db.expire_all()


def _record_skipped_rows(db, state, body, skipped):
    """Write one pending conflict per skipped row, in the page's own transaction. Names only, no values: the manager decides."""
    from app.models import SyncConflict
    now = datetime.now(timezone.utc)
    seen = set()
    for row in skipped:
        if not isinstance(row, dict):
            continue
        # One conflict per refused record: the rows after the refused insert carry no new decision for the manager.
        if (row.get("entity"), row.get("uid")) in seen:
            continue
        seen.add((row.get("entity"), row.get("uid")))
        counter = row.get("origin_counter")
        entity, uid, field = row.get("entity"), row.get("uid"), row.get("field")
        if type(counter) is not int or counter < 1 or not isinstance(entity, str) or not isinstance(uid, str):
            continue
        exists = db.scalar(select(SyncConflict.id).where(SyncConflict.device_id == state.device_id,
                                                        SyncConflict.origin_counter == counter))
        if exists is not None:
            continue
        db.add(SyncConflict(device_id=state.device_id, origin_counter=counter, entity=entity, uid=uid,
                            field=field if isinstance(field, str) and field else "*", reason="unique_collision",
                            status="pending", received_at=now))
    db.flush()


def _record_local_duplicate_conflicts(db, state, duplicates):
    """One pending conflict per record whose local copy could not be replaced, with both sides named.

    Written in the page's transaction after the refused delete's savepoint is gone, so the row survives. Reason is
    `unique_collision`: the two records carry the same natural key. The device side is the row this device already has
    (its value and its uid); main's side is the value and uid main sent.
    """
    from app.models import SyncConflict
    now = datetime.now(timezone.utc)
    seen = set()
    for row, sides in duplicates:
        if not isinstance(row, dict):
            continue
        counter = row.get("origin_counter")
        if type(counter) is not int or counter < 1 or counter in seen:
            continue
        seen.add(counter)
        field, local_value, local_uid, main_value = sides
        exists = db.scalar(select(SyncConflict.id).where(SyncConflict.device_id == state.device_id,
                                                        SyncConflict.origin_counter == counter))
        if exists is not None:
            continue
        db.add(SyncConflict(device_id=state.device_id, origin_counter=counter, entity=row.get("entity"),
                            uid=row.get("uid"), field=field, reason="unique_collision",
                            device_old_value=None if local_value is None else str(local_value),
                            device_new_value=local_uid,
                            main_value=None if main_value is None else str(main_value),
                            status="pending", received_at=now))
    db.flush()


def _audit_skipped_rows(db, state, refused):
    """One audit row per skipped row the device refused: table, uid, field, the reason and its position in the pull.

    The device screen counts these and lists them; nothing here decides anything, and no value is copied (the device
    could not use it in the first place). A row skipped twice is audited once per attempt, because each attempt is a
    real event the manager may need to see.
    """
    from app.models import AuditLog
    import json
    for row, reason in refused:
        if not isinstance(row, dict):
            continue
        entity, uid, field = row.get("entity"), row.get("uid"), row.get("field")
        if not isinstance(entity, str) or not isinstance(uid, str):
            continue
        db.add(AuditLog(actor="sync", action="sync_pull_row_skipped", entity_type=entity[:80], entity_id=uid[:80],
                        new_value=json.dumps({"field": field, "main_seq": row.get("main_seq"),
                                              "device": state.device_id}, sort_keys=True),
                        reason=(reason if isinstance(reason, str) else "refused")[:200]))
    db.flush()


def apply_pull_page(session_factory, state: DeviceState, body, *, fault=None) -> PullResult:
    """Apply one pull answer in one transaction of its own session (`session_factory()` is called once). `fault(step, index)`
    may raise to simulate a crash: the page is rolled back and the exception goes on. A database error (a unique or check
    constraint, a value too long) rolls the page back and comes back as a result, never as an exception. Commits on success,
    then moves `state.last_main_seq`."""
    if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
        return PullResult(REFUSED, "answer_not_understood")
    last = body.get("last_main_seq")
    if body.get("protocol_version") != PROTOCOL_VERSION or type(last) is not int or last < state.last_main_seq:
        return PullResult(REFUSED, "answer_not_understood")
    if (body.get("main_epoch") or None) != (state.main_epoch or None):
        return PullResult(BLOCKED, "epoch_mismatch")
    rows = body["rows"]
    checkpoint = last
    with session_factory() as db:
        previous = db.info.get(SUPPRESS_KEY, _MISSING)
        db.info[SUPPRESS_KEY] = True
        try:
            try:
                pending = {}
                skipped = []
                refused = []
                refused_records = set()   # (entity, uid) whose insert the local database refused in this page
                duplicates = []           # records whose local copy could not be replaced, for one conflict row each
                for i, row in enumerate(rows):
                    if fault is not None:
                        fault("row", i)
                    key = (row.get("entity"), row.get("uid")) if isinstance(row, dict) else None
                    if key in refused_records:
                        # Same record, already named once: dropping the row here is what stops a half-built record from
                        # reopening and poisoning every later pull with new_record_incomplete. It is not named again -
                        # not in the audit and not as a second conflict - because nothing new was decided.
                        continue
                    # A record this device does not have yet: any database refusal below is an INSERT refusal, and the
                    # rest of its rows must go with it. Checking `pending` alone missed the record whose first field row
                    # already completes its required columns (a department needs only its name), which reopened a
                    # half-built record on every later row and refused the page for good.
                    building = key in pending or _unknown_record(db, key)
                    # One row the local database refuses (a unique value main already used, for example) must not stop the
                    # page: it is isolated in its own savepoint, recorded as a pending conflict for the manager, and the rest
                    # of the page continues with the counter advancing past it (decision 54, and the 27 Nov rule that a
                    # second device making the same code takes a new serial). Without the savepoint the whole page was
                    # refused and the same page came back forever, which wedged the device for good (Main, 9 Dec 2026).
                    nested = db.begin_nested()
                    before_new = {id(o) for o in db.new}
                    try:
                        _apply_row(db, row, pending, state)
                        nested.commit()
                    except _Refused as exc:
                        # A row this device cannot use (its parent never arrived, a value it cannot decode) is skipped
                        # and audited instead of stopping the page (Main, 9 Dec 2026, decision (ب)): a device wedged
                        # on one row stops everything and nobody can see why, which is worse than a recorded gap.
                        # The row is named in the audit with its table, uid, field and the reason, and the counter
                        # moves past it so the same page is not fetched again.
                        nested.rollback()
                        if exc.reason == "row_not_acceptable":
                            # Not one bad row: the answer itself is not shaped like rows. Nothing to name in the
                            # audit, so the page is refused and nothing moves.
                            raise
                        _forget_row(db, row, pending, before_new)
                        refused.append((row, exc.reason))
                        if exc.reason == "reference_adoption_incomplete":
                            # A record that could not take its place on this device is a decision for the manager, and a
                            # decision needs both values: the row goes on the conflicts list with the device's value and
                            # uid beside main's, while the audit keeps why the device refused it (Main, 9 Dec 2026).
                            duplicates.append((row, exc.sides))
                        if exc.reason == "local_duplicate_in_use" and exc.sides is not None:
                            # Both sides, for the one conflict row this record gets. Written after the savepoint.
                            duplicates.append((row, exc.sides))
                            # The rest of this record's rows go with it: the record must stay exactly as the hotel left
                            # it, not end up half main's and half the device's while a person is still deciding.
                            refused_records.add(key)
                        if building:
                            # A row of a record this device does not have was refused: the record cannot be built at
                            # all, so its remaining rows go with it instead of reopening a half-built record that keeps
                            # the page ending new_record_incomplete. A field refused on a record the device already
                            # holds still skips only itself (decision 54).
                            refused_records.add(key)
                    except SQLAlchemyError:
                        nested.rollback()
                        _forget_row(db, row, pending, before_new)
                        skipped.append(row)
                        if building:
                            refused_records.add(key)
                if skipped:
                    _record_skipped_rows(db, state, body, skipped)
                if duplicates:
                    _record_local_duplicate_conflicts(db, state, duplicates)
                if refused:
                    _audit_skipped_rows(db, state, refused)
                if pending:
                    seqs = [q for e in pending.values() for q in e["seqs"]]
                    if not body.get("has_more"):
                        raise _Refused("new_record_incomplete")
                    if not seqs or None in seqs:
                        raise _Refused("record_split_across_pages")
                    checkpoint = min(seqs) - 1   # fetch this record's rows again with the next page
                    if checkpoint <= state.last_main_seq:
                        raise _Refused("record_split_across_pages")
                if fault is not None:
                    fault("before_commit", len(rows))
                db.commit()
            except _Refused as exc:
                db.rollback()
                return PullResult(REFUSED, exc.reason)
            except SQLAlchemyError:
                db.rollback()
                return PullResult(REFUSED, "database_rejected_a_value")
            except BaseException:
                db.rollback()
                raise
        finally:
            if previous is _MISSING:
                db.info.pop(SUPPRESS_KEY, None)
            else:
                db.info[SUPPRESS_KEY] = previous
    state.last_main_seq = checkpoint
    _note_scope_version(db, state, body.get("scope_version"))
    return PullResult(APPLIED, None, len(rows), 1)


def _note_scope_version(db, state, seen):
    """Remember the permission definition the applied answer was built from, and record a change of it once.

    The device does not stop: a device on the hotel's own network that nobody refreshed is better off with one column
    missing than standing still (Main, 9 Dec 2026). What it must not do is stay quiet about it, so the change is written
    where the sync screen reads it.
    """
    from app.models import AuditLog
    if not isinstance(seen, str) or not seen:
        return
    previous = getattr(state, "scope_version", None)
    if previous == seen:
        return
    if previous is not None:
        db.add(AuditLog(actor="sync", action="sync_scope_changed", entity_type="sync_scope",
                        entity_id=state.device_id[:80], old_value=previous, new_value=seen,
                        reason="permission_definition_changed"))
        db.commit()
    state.scope_version = seen


def pull_once(transport, session_factory, state: DeviceState, *, limit: int = DEFAULT_LIMIT, max_pages: int = MAX_PAGES,
              fault=None) -> PullResult:
    """Fetch and apply pages until main says there is no more. Stops at the first page that is not applied."""
    total = pages = 0
    while pages < max_pages:
        params = {"since": state.last_main_seq, "limit": limit}
        if state.main_epoch is not None:
            params["device_epoch"] = state.main_epoch
        try:
            status, answer = transport("GET", "/sync/pull", params=params, headers=_auth(state))
        except (OSError, urllib.error.URLError):
            return PullResult(NETWORK, "network_error", total, pages)
        answer = answer if isinstance(answer, dict) else {}
        if status == 401:
            return PullResult(UNAUTHORIZED, "unauthorized", total, pages)
        if status == 409:
            detail = answer.get("detail")
            return PullResult(BLOCKED, detail if isinstance(detail, str) and len(detail) <= 60 else "blocked", total, pages)
        if status != 200:
            return PullResult(REFUSED, "not_acceptable", total, pages)
        page = apply_pull_page(session_factory, state, answer, fault=fault)
        if page.kind != APPLIED:
            return PullResult(page.kind, page.reason, total, pages)
        total += page.rows_applied
        pages += 1
        if not answer.get("has_more"):
            return PullResult(APPLIED, None, total, pages)
    return PullResult(REFUSED, "too_many_pages", total, pages)
