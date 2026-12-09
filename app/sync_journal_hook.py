"""Stage 2 of sync wiring: the change-log hook. Journal only, no network, off by default.

When SYNC_ENABLED is false, install_if_enabled() registers nothing: no listener exists and the code
below never runs. When it is true, field edits on the four synced tables (departments, employees,
leave_types, leave_records) are written to sync_change_log on this device, in the SAME transaction as
the business change, so both commit or both roll back.

How it works:
- after_flush: read what the ORM is about to write (new, changed, deleted rows) and queue it.
  The sync_uid of a new row exists by then (assigned before insert).
- before_commit: write the queued rows with record_change(). record_change() flushes, so it cannot run
  inside a flush event.
- rollback: drop the queue (a rolled back savepoint drops only its own entries).

Rules (all "writer default", not Mo decisions, see docs/SYNC_DESIGN.md "Stage 2 writer defaults"):
- Same rights as the screens: the hook sits behind them and journals what they saved. It adds no check.
- branch_id is never journaled (rule 10: branch changes are main-only, branches have no uid).
- Journal failure while enabled raises and blocks the save. A silent gap in the log is worse.

Limits: bulk Core update()/delete() statements and raw SQL bypass ORM events and are not journaled.
No current code path uses them on these four tables (checked by grep, repeat it when adding one).
old value of an edit is read from the database before the flush when the ORM had not loaded it.
"""
from __future__ import annotations

from sqlalchemy import event, inspect as sa_inspect, select

from app.sync_change_log import record_change, stamp_main_seq
from app.sync_uid import ENTITIES, NOT_SYNCED, OUT_OF_SCOPE_REFS, PARENT_REFS
from app.sync_visibility import ROLE_ADMIN, visible_columns

SUPPRESS_KEY = "sync_journal_suppressed"  # set by the push route: rows applied from a device are not journaled again
_QUEUE_KEY = "sync_journal_queue"
_OLD_KEY = "sync_journal_old"
_MODEL_TO_ENTITY = {model: name for name, model in ENTITIES.items()}


class SyncJournalError(RuntimeError):
    pass


def _loggable(entity):
    cols = visible_columns(entity, ROLE_ADMIN)
    skip = set(OUT_OF_SCOPE_REFS.get(entity, {})) | set(NOT_SYNCED.get(entity, ()))
    return [c for c in sa_inspect(ENTITIES[entity]).columns.keys()
            if c in cols and c not in skip and c not in ("id", "sync_uid")]


def _before_flush(session, flush_context, instances):
    """Remember old values the ORM has not loaded (an expired row): after the flush they are gone."""
    if session.info.get(SUPPRESS_KEY):
        return
    olds = session.info.setdefault(_OLD_KEY, {})
    for obj in list(session.dirty):
        entity = _MODEL_TO_ENTITY.get(type(obj))
        if entity is None or obj.id is None:
            continue
        state = sa_inspect(obj)
        need = [c for c in _loggable(entity)
                if state.attrs[c].history.added and not state.attrs[c].history.deleted]
        if need:
            table = ENTITIES[entity].__table__
            with session.no_autoflush:
                row = session.execute(select(*[table.c[c] for c in need]).where(table.c.id == obj.id)).one_or_none()
            if row is not None:
                for c, v in zip(need, row):
                    olds[(id(obj), c)] = v


def _after_flush(session, flush_context):
    if session.info.get(SUPPRESS_KEY):
        return
    queue = session.info.setdefault(_QUEUE_KEY, [])
    tag = session.get_nested_transaction() or session.get_transaction()
    for obj in list(session.new):
        entity = _MODEL_TO_ENTITY.get(type(obj))
        if entity is None:
            continue
        queue.append((tag, "create", entity, obj.sync_uid, []))
        changes = [(c, None, getattr(obj, c)) for c in _loggable(entity) if getattr(obj, c) is not None]
        queue.append((tag, "set", entity, obj.sync_uid, changes))
    for obj in list(session.dirty):
        entity = _MODEL_TO_ENTITY.get(type(obj))
        if entity is None or not session.is_modified(obj):
            continue
        changes = []
        state = sa_inspect(obj)
        for c in _loggable(entity):
            hist = state.attrs[c].history
            if not hist.has_changes():
                continue
            old = hist.deleted[0] if hist.deleted else session.info.get(_OLD_KEY, {}).pop((id(obj), c), None)
            new = hist.added[0] if hist.added else None
            if old != new:
                changes.append((c, old, new))
        if changes:
            queue.append((tag, "set", entity, obj.sync_uid, changes))
    for obj in list(session.deleted):
        entity = _MODEL_TO_ENTITY.get(type(obj))
        if entity is not None:
            queue.append((tag, "delete", entity, obj.sync_uid, []))


def _parent_uid(session, entity, column, value):
    if value is None:
        return None
    parent_entity = PARENT_REFS[entity][column]
    parent = session.get(ENTITIES[parent_entity], value)
    if parent is None or parent.sync_uid is None:
        raise SyncJournalError("parent record has no sync uid")
    return parent.sync_uid


def _make_before_commit(device_id, stamp_now=False):
    def _before_commit(session):
        # The ORM flushes AFTER before_commit, so flush now to see (and queue) the pending changes.
        session.flush()
        queue = session.info.get(_QUEUE_KEY)
        if not queue:
            return
        from app.restore_lock import read_restore_epoch
        epoch = read_restore_epoch(session)
        pending, session.info[_QUEUE_KEY] = list(queue), []
        written = []
        for _tag, op, entity, uid, changes in pending:
            if op != "set":
                written.append(record_change(session, device_id=device_id, entity=entity, uid=uid, op=op,
                                             restore_epoch=epoch))
                continue
            for column, old, new in changes:
                field = column
                if column in PARENT_REFS.get(entity, {}):
                    field = column[:-3] + "_uid"
                    old, new = (_parent_uid(session, entity, column, v) for v in (old, new))
                written.append(record_change(session, device_id=device_id, entity=entity, uid=uid, field=field,
                                             old=old, new=new, restore_epoch=epoch))
        # Main numbers its own edits as it writes them, in this transaction, in this order. Leaving them unnumbered
        # until the next GET /sync/pull let a row written later take a lower main_seq than one written earlier: a main
        # row written at 06.403 waited for a pull while the correction row written 1.5 s later took its number in the
        # push, so the newer row exported first (Main, 9 Dec 2026, rows id=34 and id=36). A device chains on its own
        # origin_counter, so the swap never lost a change, but the export order no longer matched the write order.
        if stamp_now and written:
            stamp_main_seq(session, written)
    return _before_commit


def _after_soft_rollback(session, previous_transaction):
    queue = session.info.get(_QUEUE_KEY)
    if not queue:
        return
    if previous_transaction.parent is None:
        session.info[_QUEUE_KEY] = []
        return
    session.info[_QUEUE_KEY] = [q for q in queue if previous_transaction not in _tags_chain(q[0])]


def _tags_chain(tx):
    out = []
    while tx is not None:
        out.append(tx)
        tx = tx.parent
    return out


_installed = {}


def install(target, device_id="main", stamp_now=False):
    """Register the hook on a sessionmaker or Session class. Safe to call twice.

    stamp_now is true on the main device: its own edits are numbered when they are written (see _make_before_commit).
    """
    if id(target) in _installed:
        return
    before_commit = _make_before_commit(device_id, stamp_now=stamp_now)
    pairs = [("before_flush", _before_flush), ("after_flush", _after_flush), ("before_commit", before_commit),
             ("after_soft_rollback", _after_soft_rollback)]
    for name, fn in pairs:
        event.listen(target, name, fn)
    _installed[id(target)] = (target, pairs)


def uninstall(target):
    entry = _installed.pop(id(target), None)
    if entry:
        for name, fn in entry[1]:
            event.remove(target, name, fn)


def is_installed(target):
    return id(target) in _installed


def install_if_enabled(settings, target=None):
    if not getattr(settings, "sync_enabled", False):
        return False
    if target is None:
        from app.db import SessionLocal
        target = SessionLocal
    install(target, getattr(settings, "sync_device_id", "main") or "main",
            stamp_now=getattr(settings, "sync_device_role", "main") == "main")
    return True
