"""Full snapshot at first pairing (Main, 9 Dec 2026, decision (أ) from the sync review).

Why this exists: the change journal only holds changes made after sync was switched on. A row typed before that (an
employee hired last year, a department, a leave type) has no journal row, so a newly paired device pulling from
`since=0` never hears about it: the laptop opens with an empty staff list. A child row whose parent is missing is worse,
because the pull cannot build the record at all.

What it does: for every replicated row, write one `set` row for each syncable field that has no journal row yet. The
device then receives the current state through the ordinary pull, the ordinary applier and the ordinary role filter, so
there is no second code path that could disagree with the first one.

Rules kept here:
- Idempotent per (entity, uid, field): a field that already has a journal row is left alone, so a second call writes
  nothing and an edited field is never re-sent with a value from an older moment.
- Every row goes through record_change(), so the hash chain, the snapshot encoding and the column-visibility rule are
  the ones every other row uses. Nothing is invented for a column the administrator may not read.
- A reference to an entity with no uid yet (a branch) is skipped by the same rule record_change applies, not by a guess.
- A row whose sync_uid is still empty cannot be logged and is skipped and counted, never given a uid here: assigning a
  uid is a migration's job, and doing it inside a pull would change a row without an audit row.
- The caller owns the transaction. The pull route calls this in its own short session and commits there, because the
  pull itself is a read and must not commit the request's session.
"""
from __future__ import annotations

from sqlalchemy import select, text

from app.models import SyncChangeLog
from app.sync_change_log import SyncLogError, field_is_syncable, record_change
from app.sync_uid import ENTITIES, OUT_OF_SCOPE_REFS, PARENT_REFS
from app.sync_visibility import ROLE_ADMIN, visible_columns


def _logged_pairs(db, entity):
    """(uid, field) pairs that already have a journal row for this entity, whatever device wrote it."""
    return {(uid, field) for uid, field in
            db.execute(select(SyncChangeLog.uid, SyncChangeLog.field).where(SyncChangeLog.entity == entity)).all()}


def fields_to_send(entity):
    """(journal field name, column name) for every column the log may carry for this entity, in a stable order."""
    refs = PARENT_REFS.get(entity, {})
    out_of_scope = OUT_OF_SCOPE_REFS.get(entity, {})
    pairs = []
    for column in sorted(visible_columns(entity, ROLE_ADMIN)):
        if column in ("id", "sync_uid") or column in out_of_scope:
            continue
        field = column[:-3] + "_uid" if column in refs else column
        if not field_is_syncable(entity, field):
            continue
        pairs.append((field, column))
    return pairs


def _parent_uid(db, entity, column, value):
    """The parent's sync_uid for a reference column, or None when the parent row or its uid is missing."""
    if value is None:
        return None
    parent_entity = PARENT_REFS[entity][column]
    parent = db.get(ENTITIES[parent_entity], value)
    return None if parent is None else parent.sync_uid


def ensure_baseline(db, *, device_id):
    """Write the current state of every replicated row as journal rows. Returns {'written': n, 'skipped': n}.

    Runs in the caller's transaction and never commits. Safe to call on every first pull: a field that already has a
    journal row is not written again.
    """
    if db.get_bind().dialect.name == "postgresql":
        # One baseline pass at a time. Two devices pairing at once would otherwise both read "this field is missing"
        # and both write it; the pass is idempotent, but the second writer would append a duplicate row for the same
        # value. Taken before the main_seq lock the pull route takes later, so the order is the same everywhere.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('sync_change_log:baseline'))"))
    written = skipped = 0
    for entity, model in ENTITIES.items():
        pairs = fields_to_send(entity)
        if not pairs:
            continue
        logged = _logged_pairs(db, entity)
        refs = PARENT_REFS.get(entity, {})
        for row in db.scalars(select(model).where(model.sync_uid.is_not(None))).all():
            for field, column in pairs:
                if (row.sync_uid, field) in logged:
                    continue
                value = _parent_uid(db, entity, column, getattr(row, column)) if column in refs else getattr(row, column)
                if column in refs and getattr(row, column) is not None and value is None:
                    skipped += 1            # the parent has no uid yet: the log would carry an integer id
                    continue
                try:
                    record_change(db, device_id=device_id, entity=entity, uid=row.sync_uid, field=field, new=value)
                except SyncLogError:
                    skipped += 1
                    continue
                written += 1
    return {"written": written, "skipped": skipped}
