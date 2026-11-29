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
- A row for a record this device does not have stops the page (`record_not_found`): create markers are not sent yet, and
  skipping the row would lose data silently. This is a known limit until creates travel through pull (open design point).
- Nothing here reads or writes a salary rule: main already filters what this role may read, and the device stores what main sent.
"""
from __future__ import annotations

import urllib.error
from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError

from app.sync_apply_writer import OpRefused, _check_type, _column_name, _find, _model
from app.sync_change_log import SyncLogError, field_is_syncable, value_of
from app.sync_device_client import (APPLIED, BLOCKED, NETWORK, PROTOCOL_VERSION, REFUSED, UNAUTHORIZED, DeviceState,
                                    _auth)
from app.sync_journal_hook import SUPPRESS_KEY
from app.sync_uid import ENTITIES, UnknownParent, uids_to_refs
from app.sync_uid_mixin import canonical_uid

DEFAULT_LIMIT = 500
MAX_PAGES = 100   # writer default: one pull_once never loops forever


@dataclass(frozen=True)
class PullResult:
    kind: str
    reason: str | None = None
    rows_applied: int = 0
    pages: int = 0


class _Refused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _apply_row(db, row):
    if not isinstance(row, dict):
        raise _Refused("row_not_acceptable")
    entity, uid, field, op = row.get("entity"), row.get("uid"), row.get("field"), row.get("op", "set")   # main's answer has no op key
    counter = row.get("origin_counter") if type(row.get("origin_counter")) is int else 0
    if op != "set" or entity not in ENTITIES or not isinstance(field, str) or field == "*":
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
    obj = _find(db, entity, uid)
    if obj is None:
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
    setattr(obj, column, value)
    db.flush()


_MISSING = object()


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
    with session_factory() as db:
        previous = db.info.get(SUPPRESS_KEY, _MISSING)
        db.info[SUPPRESS_KEY] = True
        try:
            try:
                for i, row in enumerate(rows):
                    if fault is not None:
                        fault("row", i)
                    _apply_row(db, row)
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
    state.last_main_seq = last
    return PullResult(APPLIED, None, len(rows), 1)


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
