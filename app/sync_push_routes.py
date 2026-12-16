# ruff: noqa: B008
"""Stage 4b of device sync: the push endpoint (device to main). JSON only, no screen, main device only, off by default.

POST /sync/push  (device token). One request is one session, applied in ONE transaction or not at all (rule 6).
Everything is decided by app/sync_executor.apply_session; this module only builds its inputs and maps the result.
- 200 {"outcome": "applied"}: rows applied, conflicts (if any) listed for the administrator, counter chain advanced.
- 200 {"outcome": "returned"}: the device may not make a change in the session (edit policy). Nothing applied; the
  administrator is shown a names-only warning (no alert channel yet) and the session waits for the device to resend
  without that change.
- 409 refused / blocked: unknown or revoked device, restore guard (device ahead, older or different epoch), another
  returned session pending, protocol version.
- 422: the session is not acceptable as sent (broken chain, unsupported change in this version, value invalid). Nothing
  is applied. The answer names a reason and a counter, never a value.
All pushes are serialised by one database lock, so the inputs read for planning are not stale when the plan runs.
Applied writes are not journaled by the stage 2 hook (the device rows are imported into the log with their own counters).
Writer default (not a Mo decision): the epoch number is the part of the restore epoch before the dash.
"""
import json
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import SyncChangeLog, SyncDeviceState, SyncReturnedSession
from app.restore_lock import read_restore_epoch
from app.sync_journal_hook import SUPPRESS_KEY
from app.sync_refused_pushes import record_refused_push
from app.sync_apply_writer import (MAIN_ONLY_EDIT_FIELDS, MAIN_ONLY_EDIT_MESSAGE, OpRefused, apply_op,
                                   build_context, may_edit, pending_incomplete, precheck, take_corrections,
                                   validate_touched)
from app.sync_change_log import SyncLogError, record_change, stamp_main_seq
from app.sync_executor import APPLIED, PROTOCOL_VERSION, RETURNED_SESSION, apply_session
from app.sync_pairing_routes import require_sync_device
from app.sync_uid_mixin import SyncUidError

MAX_ROWS = 1000  # writer default
MAX_BODY_BYTES = 5 * 1024 * 1024  # writer default: larger requests are refused before they are parsed
_EPOCH_RE = re.compile(r"^([0-9]{1,18})-[0-9a-f]{1,32}$")


class PushRow(BaseModel):
    origin_device_id: str = Field(max_length=64)
    origin_counter: int = Field(ge=1, le=2 ** 62)
    prev_hash: str = Field(max_length=64)
    row_hash: str = Field(max_length=64)
    op: str = Field(max_length=10)
    entity: str = Field(max_length=40)
    uid: str = Field(max_length=36)
    field: str = Field(max_length=80)
    old_value: str | None = Field(default=None, max_length=300000)
    new_value: str | None = Field(default=None, max_length=300000)
    local_time: str = Field(max_length=27)
    restore_epoch: str | None = Field(default=None, max_length=128)


class PushBody(BaseModel):
    protocol_version: int
    device_epoch: str | None = Field(default=None, max_length=128)
    device_last_synced_counter: int = Field(ge=0, le=2 ** 62)
    rows: list[PushRow] = Field(max_length=MAX_ROWS)
    # uid -> the device's full copy of that record (JSON of encoded values). Sent for every record the session touches,
    # because the device cannot know which row main will refuse as an edit on a deleted record. An accepted undelete
    # rebuilds the record from it (9 Dec 2026, decision (ج)).
    record_snapshots: dict[str, str] = Field(default_factory=dict)


def epoch_number(value):
    """None (never restored) is 0. A text like '1764331200-ab12cd' is its unix seconds. Anything else is unusable."""
    if value is None:
        return 0
    match = _EPOCH_RE.match(value)
    if match is None:
        raise SyncLogError("restore epoch is not in the expected form")
    return int(match.group(1))


def _json(data, status=200):
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


async def _capped_body(request: Request) -> bytes:
    """The raw request, refused with 413 as soon as it is over the cap (declared length first, then what arrives)."""
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
        raise HTTPException(status_code=413, detail="request too large")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="request too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _record_refusal(db, *, device, body, state, rows, main_epoch, reason) -> None:
    """Record a refused push, whatever refused it, so the device is visible on /sync/refused and not simply stuck.

    The recording never raises: a logging fault must not change the answer the device gets (app/sync_refused_pushes.py).
    """
    record_refused_push(db, device_id=device.device_id,
                        role=(getattr(state, "role", "") if state is not None else ""),
                        reason=reason, device_epoch=getattr(body, "device_epoch", None),
                        main_epoch=main_epoch or "", rows=rows or [])


def sync_push_router(main_device_id="main"):
    router = APIRouter()

    @router.post("/sync/push")
    def push(raw: bytes = Depends(_capped_body), db: Session = Depends(get_db),
             device: SyncDeviceState = Depends(require_sync_device)):
        try:
            body = PushBody.model_validate_json(raw)
        except ValidationError:
            return _json({"outcome": "refused", "reason": "body_not_acceptable"}, 422)
        db.info[SUPPRESS_KEY] = True
        try:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("SELECT pg_advisory_xact_lock(hashtext('sync:push'))"))
            state = db.get(SyncDeviceState, device.device_id, with_for_update=True, populate_existing=True)   # re-read: auth loaded a copy before the lock wait
            if state is None or state.status != "active":
                db.rollback()
                return _json({"detail": "unauthorized"}, 401)
            rows = [r.model_dump() for r in body.rows]
            refusal = precheck(state.role, rows)
            if refusal is not None:
                # A row-level refusal: the answer names the row and its counter, so the device fixes it and re-sends.
                # It is not the stopped-device case, so nothing is put on the administrator's screen
                # (test_other_refusals_write_no_record, 16 Dec 2026).
                db.rollback()
                return _json({"outcome": "refused", **refusal}, 422)
            from app.sync_repair import repair_required
            if repair_required(db):
                db.rollback()
                _record_refusal(db, device=device, body=body, state=state, rows=rows,
                                main_epoch=None, reason="repair_required")
                return _json({"outcome": "refused", "reason": "repair_required"}, 409)
            main_text = read_restore_epoch(db)
            main_epoch, device_epoch = epoch_number(main_text), epoch_number(body.device_epoch)
            if main_epoch == device_epoch and (main_text or None) != (body.device_epoch or None):
                db.rollback()
                record_refused_push(db, device_id=device.device_id, role=state.role, reason="epoch_mismatch",
                                    device_epoch=body.device_epoch, main_epoch=main_text, rows=rows)
                return _json({"outcome": "refused", "reason": "epoch_mismatch"}, 409)
            counters = [r["origin_counter"] for r in rows]
            applied = {}
            if counters:
                held = db.execute(select(SyncChangeLog.origin_counter, SyncChangeLog.row_hash).where(
                    SyncChangeLog.origin_device_id == state.device_id,
                    SyncChangeLog.origin_counter >= max(1, min(counters) - 1))).all()
                applied = {c: h for c, h in held}
            main_values, main_deleted, main_touched = build_context(
                db, rows, device_id=state.device_id, base_main_seq=state.last_main_seq_acked)
            result = apply_session(
                db, device_id=state.device_id, role=state.role, rows=rows, applied=applied,
                main_values=main_values, main_deleted=main_deleted, main_touched=main_touched,
                may_edit=may_edit, apply_op=apply_op, main_epoch=main_epoch, device_epoch=device_epoch,
                record_snapshots=body.record_snapshots,
                device_last_synced_counter=body.device_last_synced_counter,
                protocol_version=body.protocol_version, now=datetime.now(timezone.utc))
            if result.outcome == APPLIED:
                if pending_incomplete(db):
                    db.rollback()
                    _record_refusal(db, device=device, body=body, state=state, rows=rows,
                                    main_epoch=main_text, reason="incomplete_record")
                    return _json({"outcome": "refused", "reason": "incomplete_record"}, 422)
                validate_touched(db, rows, device_id=state.device_id)
                corrections = take_corrections(db)
                if corrections:   # main's own rows say what main kept, after the device's rows in the numbering
                    stamp_main_seq(db, [record_change(
                        db, device_id=main_device_id, entity=e, uid=u, field=f, old=old, new=new, restore_epoch=main_text)
                        for e, u, f, old, new in corrections])
                db.commit()
                return _json({"outcome": "applied", "last_counter": result.last_counter,
                              "conflicts": result.conflicts, "session_digest": result.session_digest,
                              "protocol_version": PROTOCOL_VERSION, "main_epoch": main_text})
            if result.outcome == RETURNED_SESSION:
                db.commit()
                payload = {"outcome": "returned", "reason": result.reason,
                           "session_digest": result.session_digest}
                if result.reason == "not_editable":   # Q4: tell the operator the main-only rule
                    stored = db.scalar(select(SyncReturnedSession).where(
                        SyncReturnedSession.device_id == state.device_id,
                        SyncReturnedSession.session_digest == result.session_digest))
                    if stored is not None:
                        warning = json.loads(stored.warning_json)
                        if (warning.get("entity"), warning.get("field")) in MAIN_ONLY_EDIT_FIELDS:
                            payload["message"] = MAIN_ONLY_EDIT_MESSAGE
                return _json(payload)
            db.rollback()
            # Every refused session is recorded, whatever its reason: a refusal the administrator cannot see is a device
            # that stops with no way forward (10 Dec 2026).
            record_refused_push(db, device_id=device.device_id, role=state.role, reason=result.reason,
                                device_epoch=body.device_epoch, main_epoch=main_text, rows=rows)
            return _json({"outcome": result.outcome, "reason": result.reason}, 409)
        except OpRefused as exc:
            db.rollback()
            # The refusal is recorded here too: a device refused for a rule its session broke retried the same refusal
            # for ever with nothing on the administrator's screen (review, 16 Dec 2026).
            _record_refusal(db, device=device, body=body, state=locals().get("state"),
                            rows=locals().get("rows"), main_epoch=locals().get("main_text"),
                            reason=exc.reason)
            return _json({"outcome": "refused", "reason": exc.reason, "origin_counter": exc.counter}, 422)
        except (SyncLogError, SyncUidError):
            # The two classes the sync core raises for a session it cannot accept: broken chain, unknown uid, bad shape,
            # unusable epoch. Nothing is applied. Only these: a bare ValueError is a fault in the code, and dressing a
            # fault as "this session is not acceptable" tells the device to retry the same refusal for ever and hides the
            # bug from every log (16 Dec 2026: an unpack of the wrong shape was reported this way).
            db.rollback()
            _record_refusal(db, device=device, body=body, state=locals().get("state"),
                            rows=locals().get("rows"), main_epoch=locals().get("main_text"),
                            reason="session_not_acceptable")
            return _json({"outcome": "refused", "reason": "session_not_acceptable"}, 422)
        except (IntegrityError, DataError):
            # A value the device sent that the database itself rejected (unique, range, type). Any other database error
            # is a fault in the code or in the connection and is left to surface as one.
            db.rollback()
            _record_refusal(db, device=device, body=body, state=locals().get("state"),
                            rows=locals().get("rows"), main_epoch=locals().get("main_text"),
                            reason="database_rejected_a_value")
            return _json({"outcome": "refused", "reason": "database_rejected_a_value"}, 409)

    return router


def register_sync_push_routes(app, *, enabled: bool, main_device_id: str = "main") -> bool:
    if not enabled:
        return False
    app.include_router(sync_push_router(main_device_id))
    return True
