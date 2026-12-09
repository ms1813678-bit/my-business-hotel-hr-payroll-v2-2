# ruff: noqa: B008
"""Stage 1 of device sync: an admin-only status page. No data moves, nothing is read from or written to sync tables.

The router is registered only when SYNC_ENABLED is true (default false). When off, the route does not exist."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.csrf import get_csrf_token
from app.db import get_db
from app.dependencies import ROLE_LABELS, require_staff_write
from app.sync_repair import repair_required
from app.models import AdminAccount, SyncDeviceState, SyncRefusedPush
from app.sync_auto import CAIRO


def _devices(db):
    """Device list for the main device (Q6.1 mockup 1). Names, roles, state and last contact only, never data. A device with an
    open refused push is shown as refused after a restore; a revoked one as stopped."""
    refused = set(db.scalars(select(SyncRefusedPush.device_id).where(SyncRefusedPush.status == "open")).all())
    out = []
    for d in db.scalars(select(SyncDeviceState).order_by(SyncDeviceState.device_id)).all():
        state = "stopped" if d.status == "revoked" else "refused" if d.device_id in refused else "ok"
        out.append(dict(device_id=d.device_id, role_label=ROLE_LABELS.get(d.role, d.role), state=state,
                        last=d.last_received_at.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M") if d.last_received_at else None))
    return out


def sync_status_router(templates, *, role: str):
    router = APIRouter()

    @router.get("/sync/status")
    def sync_status(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        response = templates.TemplateResponse(request=request, name="sync_status.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), device_role=role,
            devices=_devices(db) if role == "main" else [],
            repair_required=repair_required(db),
            restore_epoch=getattr(request.state, "restore_epoch", None)))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/sync/conflicts")
    def sync_conflicts(db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        """Every conflict waiting for the manager's decision, newest first. Names and both values, because this list exists
        to let one person decide; it is served on the main device only (the table is never exported to a device).

        Main, 9 Dec 2026: a row a device could not apply is recorded here as pending instead of wedging the device, and the
        list has to be readable before anyone can decide it.
        """
        from app.models import SyncConflict
        rows = db.scalars(select(SyncConflict).where(SyncConflict.status == "pending")
                          .order_by(SyncConflict.received_at.desc(), SyncConflict.id.desc()).limit(500)).all()
        return {"count": len(rows), "conflicts": [
            {"id": r.id, "device_id": r.device_id, "origin_counter": r.origin_counter, "entity": r.entity,
             "uid": r.uid, "field": r.field, "reason": r.reason, "status": r.status,
             "device_old_value": r.device_old_value, "device_new_value": r.device_new_value,
             "main_value": r.main_value,
             "received_at": r.received_at.isoformat() if r.received_at else None}
            for r in rows]}

    return router


def register_sync_routes(app, templates, *, enabled: bool, role: str) -> bool:
    """Register the sync routes only when enabled. Returns whether anything was registered."""
    if not enabled:
        return False
    app.include_router(sync_status_router(templates, role=role))
    return True
