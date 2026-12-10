# ruff: noqa: B008
"""Stage 4a of device sync: the pull endpoint (main -> device). JSON only, no screen, off by default.

GET /sync/pull?since=N&limit=L  (device token, see app/sync_pairing_routes.py)
- Numbers the main device's own unnumbered journal rows first (stage 2 hook writes them without a main_seq).
- Returns the accepted change-log rows after `since`, new values only, filtered to what the device's role may read
  (app/sync_device_export.py). Rows the device itself sent are not echoed back.
- `last_main_seq` is the last row of the batch BEFORE filtering, so a device whose role may see none of a batch
  still moves forward. `has_more` says to call again with since=last_main_seq.
- `device_epoch` (optional, the restore epoch the device last saw, from pairing or a previous pull): refused with 409
  "epoch_mismatch" when it differs from this main's. After a restore every older device is refused until an
  administrator decides (rule 9). Writer default, not a Mo decision.
- A `since` ahead of the main log is refused with 409: the device is ahead of this main (for example the main was
  restored from an older backup). Nothing is sent and nothing changes (SYNC_DESIGN rule 9).
Writer defaults (not Mo decisions): default batch 500, maximum 1000.
Concurrency: the numbering lock is taken BEFORE the unnumbered rows are read, so two first pulls at once cannot both
try to number the same rows (the append-only trigger would raise and one request would fail with 500).
Markers and the derived branch name are sent (source: none - inherited from a0f0ab1d):
- a create/delete marker (field "*") travels for an entity the device's role may see at all
  (app.sync_device_export.marker_entities), because a marker has no column for the column rule to judge;
- a role that may read branch_name gets the derived employees/branch_name row, so a device learns which branch its
  employee belongs to; `branch_id` itself is still never sent.
"""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Branch, Employee, SyncChangeLog, SyncDeviceState
from app.restore_lock import read_restore_epoch
from app.sync_baseline import ensure_baseline
from app.sync_change_log import export_changes, stamp_main_seq
from app.sync_device_export import filter_rows, marker_entities
from app.sync_visibility import scope_version
from app.sync_executor import PROTOCOL_VERSION
from app.sync_pairing_routes import require_sync_device

DEFAULT_LIMIT = 500
MAX_LIMIT = 1000


def _branch_name_for(db):
    """uid -> the employee's branch row, for the derived branch_name row the export adds.

    Reads by sync_uid so the device never needs the branch id, and returns None when the employee or branch is gone so
    the export simply leaves the row out.
    """
    def resolve(uid):
        employee = db.scalar(select(Employee).where(Employee.sync_uid == uid))
        if employee is None or employee.branch_id is None:
            return None
        return db.get(Branch, employee.branch_id)
    return resolve


def serves_devices(settings) -> bool:
    """Only the main device, and only with SYNC_ENABLED, answers other devices (pairing, pull, later push)."""
    return bool(settings.sync_enabled) and settings.sync_device_role == "main"


def sync_pull_router(*, main_device_id: str):
    router = APIRouter()

    @router.get("/sync/pull")
    def pull(since: int = Query(0, ge=0), limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
             device_epoch: str | None = Query(None, max_length=128),
             db: Session = Depends(get_db), device: SyncDeviceState = Depends(require_sync_device)):
        if since == 0:
            # A device that has never pulled gets the current state of every replicated row first, so a row typed
            # before sync existed is not invisible to it. Written in this transaction: the pull already writes here
            # (it stamps main_seq and moves the ack), and a refusal path that rolls back leaves nothing behind.
            ensure_baseline(db, device_id=main_device_id)
        state = db.get(SyncDeviceState, device.device_id, with_for_update=True)
        if state is None or state.status != "active":
            return JSONResponse({"detail": "unauthorized"}, status_code=401)
        from app.sync_repair import repair_required
        if repair_required(db):
            db.rollback()
            return JSONResponse({"detail": "repair_required"}, status_code=409, headers={"Cache-Control": "no-store"})
        main_epoch = read_restore_epoch(db)
        if (device_epoch or None) != (main_epoch or None):
            db.rollback()
            return JSONResponse({"detail": "epoch_mismatch"}, status_code=409, headers={"Cache-Control": "no-store"})
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext('sync_change_log:main_seq'))"))  # before the read
        own = db.scalars(select(SyncChangeLog).where(
            SyncChangeLog.origin_device_id == main_device_id, SyncChangeLog.main_seq.is_(None))
            .order_by(SyncChangeLog.origin_counter)).all()
        top = stamp_main_seq(db, own)
        if since > top:
            db.rollback()
            return JSONResponse({"detail": "device is ahead of this main"}, status_code=409,
                                headers={"Cache-Control": "no-store"})
        batch = export_changes(db, since, limit + 1)
        has_more = len(batch) > limit
        batch = batch[:limit]
        last = batch[-1]["main_seq"] if batch else since
        rows = filter_rows([r for r in batch if r["origin_device_id"] != state.device_id], state.role,
                           branch_name_for=_branch_name_for(db), markers=marker_entities(state.role))
        state.last_main_seq_acked = max(state.last_main_seq_acked, since)
        body = {"protocol_version": PROTOCOL_VERSION, "main_epoch": main_epoch,
                # What this answer was built from: a device that pulled under another definition has silently missed
                # the rows that were filtered out in between, and this is how it finds out (source: none - inherited from 699a22a4).
                "scope_version": scope_version(state.role),
                "rows": rows, "last_main_seq": last, "has_more": has_more}
        db.commit()
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    return router


def register_sync_pull_routes(app, *, enabled: bool, main_device_id: str) -> bool:
    if not enabled:
        return False
    app.include_router(sync_pull_router(main_device_id=main_device_id))
    return True
