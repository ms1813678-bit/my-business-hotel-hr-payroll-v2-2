# ruff: noqa: B008
"""Device sync: what a device needs to rebaseline after a restore of main. JSON only, off with SYNC_ENABLED, no screen.

POST /sync/rebaseline  (device token, any active device, no body)
Answers what main holds about THIS device and its own restore epoch, so a refused device can decide locally whether it
can continue under its id (see docs/SYNC_DESIGN.md "Rebaseline after a restore"):
  {"protocol_version": 1, "main_epoch": text or null, "known_counter": N, "tail_hash": hash of main's row N of this
   device, or null when N is 0}
Names and numbers only: no value, no other device's data. Writes one audit row (device id and known counter), so the
administrator can see that a device asked. It changes nothing else. Writer default, not a Mo decision.
"""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import SyncChangeLog, SyncDeviceState
from app.restore_lock import read_restore_epoch
from app.sync_executor import PROTOCOL_VERSION
from app.sync_pairing_routes import _audit, require_sync_device


def sync_rebaseline_router():
    router = APIRouter()

    @router.post("/sync/rebaseline")
    def rebaseline_info(db: Session = Depends(get_db), device: SyncDeviceState = Depends(require_sync_device)):
        state = db.get(SyncDeviceState, device.device_id, with_for_update=True)
        if state is None or state.status != "active":
            db.rollback()
            return JSONResponse({"detail": "unauthorized"}, status_code=401, headers={"Cache-Control": "no-store"})
        known = state.last_counter_received
        tail = None
        if known > 0:
            tail = db.scalar(select(SyncChangeLog.row_hash).where(
                SyncChangeLog.origin_device_id == state.device_id, SyncChangeLog.origin_counter == known))
        _audit(db, "device:" + state.device_id, "sync_device_rebaseline_asked", state.device_id, str(known))
        body = {"protocol_version": PROTOCOL_VERSION, "main_epoch": read_restore_epoch(db),
                "known_counter": known, "tail_hash": tail}
        db.commit()
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    return router


def register_sync_rebaseline_routes(app, *, enabled: bool) -> bool:
    if not enabled:
        return False
    app.include_router(sync_rebaseline_router())
    return True
