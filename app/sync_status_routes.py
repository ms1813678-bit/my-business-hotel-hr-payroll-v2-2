# ruff: noqa: B008
"""Stage 1 of device sync: an admin-only status page. No data moves, nothing is read from or written to sync tables.

The router is registered only when SYNC_ENABLED is true (default false). When off, the route does not exist."""
import json

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import ROLE_LABELS, require_staff_write
from app.sync_repair import repair_required
from app.models import AdminAccount, AuditLog, SyncDeviceState, SyncRefusedPush
from app.sync_auto import CAIRO
from app.sync_skip_labels import skip_reason_sentence

# A decision can only be applied where a rule exists for it: accept has meaning for a changed field and for a delete
# against an edit. Everything else is reject-only, which is what the screen offers (SYNC_DESIGN D4).
ACCEPT_REASONS = frozenset({"same_field_changed", "delete_against_edit"})
# Reasons whose accept is an explicit undelete, built from the copy the device sent.
UNDELETE_REASONS = frozenset({"edit_on_deleted", "create_on_deleted"})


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


SKIPPED_ACTION = "sync_pull_row_skipped"
OVERWRITE_ACTION = "sync_pull_main_value_overwrote_device"


def _skipped_rows(db, limit=50):
    """Pull rows this device could not use, newest first: table, uid, field, reason and when (Main, 9 Dec 2026).

    They are named here because a row skipped in the pull used to stop the whole device with no trace; the manager
    has to see which rows are waiting, not only how many.
    """
    rows = db.scalars(select(AuditLog).where(AuditLog.action == SKIPPED_ACTION)
                      .order_by(AuditLog.id.desc()).limit(limit)).all()
    out = []
    for row in rows:
        field = None
        try:
            field = json.loads(row.new_value or "{}").get("field")
        except ValueError:
            field = None
        out.append(dict(entity=row.entity_type, uid=row.entity_id, field=field or "—",
                        # The code never reaches the screen: the manager reads a sentence (Main, 9 Dec 2026).
                        reason=skip_reason_sentence(row.reason),
                        when=row.created_at.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M") if row.created_at else None))
    return out


def _overwrites(db, limit=50):
    """Reference values main changed on rows this device already had, with both values (Main, 9 Dec 2026).

    Main is the reference for reference data, so these are not decisions waiting for the manager - but he has to be able
    to see that the value he typed was replaced, and by what.
    """
    rows = db.scalars(select(AuditLog).where(AuditLog.action == OVERWRITE_ACTION)
                      .order_by(AuditLog.id.desc()).limit(limit)).all()
    out = []
    for row in rows:
        try:
            data = json.loads(row.new_value or "{}")
        except ValueError:
            data = {}
        out.append(dict(entity=row.entity_type, uid=row.entity_id, field=data.get("field") or "—",
                        device_old_value=data.get("device_old_value"), main_value=data.get("main_value"),
                        when=row.created_at.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M") if row.created_at else None))
    return out


def _serves_auto_sync():
    """The refresh button exists only where the sync-now page exists (a secondary device with sync on)."""
    try:
        from app.config import settings as app_settings
        from app.sync_auto import serves_auto_sync
        return bool(serves_auto_sync(app_settings))
    except Exception:
        return False


def _scope_changed(db):
    """True while the permission definition changed after this device's last full refresh.

    Main, 9 Dec 2026: the device keeps working, but the manager has to see that rows were filtered out under an older
    definition. Nothing clears this except a full refresh, so it cannot be missed by accident.
    """
    changed = db.scalar(select(func.max(AuditLog.id)).where(AuditLog.action == "sync_scope_changed"))
    if changed is None:
        return False
    refreshed = db.scalar(select(func.max(AuditLog.id)).where(AuditLog.action == "sync_scope_refreshed"))
    return refreshed is None or changed > refreshed


def sync_status_router(templates, *, role: str):
    router = APIRouter()

    @router.get("/sync/status")
    def sync_status(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        response = templates.TemplateResponse(request=request, name="sync_status.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), device_role=role,
            devices=_devices(db) if role == "main" else [],
            skipped=_skipped_rows(db),
            overwrites=_overwrites(db),
            repair_required=repair_required(db),
            scope_changed=_scope_changed(db),
            can_refresh=_serves_auto_sync(),
            restore_epoch=getattr(request.state, "restore_epoch", None)))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/sync/conflicts")
    def sync_conflicts(request: Request, format: str = "", db: Session = Depends(get_db),
                       admin: AdminAccount = Depends(require_staff_write)):
        """Every conflict waiting for the manager's decision, newest first (Main, 9 Dec 2026).

        A row a device could not apply is recorded here as pending instead of wedging the device, and the manager decides it
        on this screen: reject is always offered, accept only where a rule exists to apply it. `?format=json` gives the same
        list to a script.
        """
        from app.models import SyncConflict
        rows = db.scalars(select(SyncConflict).where(SyncConflict.status == "pending")
                          .order_by(SyncConflict.received_at.desc(), SyncConflict.id.desc()).limit(500)).all()
        if format == "json":
            return {"count": len(rows), "conflicts": [
                {"id": r.id, "device_id": r.device_id, "origin_counter": r.origin_counter, "entity": r.entity,
                 "uid": r.uid, "field": r.field, "reason": r.reason, "status": r.status,
                 "device_old_value": r.device_old_value, "device_new_value": r.device_new_value,
                 "main_value": r.main_value,
                 "received_at": r.received_at.isoformat() if r.received_at else None}
                for r in rows]}
        def shown(value, entity, uid, field):
            """The value as the manager should read it: the log stores snapshot text, not the value itself."""
            if value is None:
                return None
            from app.sync_change_log import value_of
            try:
                decoded = value_of(value, entity, uid, field)
            except Exception:
                return value
            return "—" if decoded is None else str(decoded)

        response = templates.TemplateResponse(request=request, name="sync_conflicts.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), device_role=role,
            conflicts=[dict(id=r.id, device_id=r.device_id, origin_counter=r.origin_counter, entity=r.entity,
                            uid=r.uid, field=r.field, reason=r.reason,
                            device_old_value=shown(r.device_old_value, r.entity, r.uid, r.field),
                            device_new_value=shown(r.device_new_value, r.entity, r.uid, r.field),
                            main_value=shown(r.main_value, r.entity, r.uid, r.field),
                            received_at=r.received_at.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M") if r.received_at else None,
                            # Accept on an edit on a deleted record is an explicit undelete built from the copy the
                            # device sent. With no stored copy there is nothing to rebuild the record from, so the
                            # button is closed and the row says why instead of half working (Main, 9 Dec 2026, (ج)).
                            can_accept=r.reason in ACCEPT_REASONS or (
                                r.reason in UNDELETE_REASONS and bool(r.record_snapshot)),
                            accept_closed_reason=(r.reason in UNDELETE_REASONS and not r.record_snapshot))
                       for r in rows],
            decision_error=request.query_params.get("error")))
        response.headers["Cache-Control"] = "no-store"
        return response

    # P0: this route writes, so it carries the CSRF guard like every other unsafe method. It had only the role guard,
    # so a cross-site form could decide a conflict on the manager's behalf.
    @router.post("/sync/conflicts/{conflict_id}/decide", dependencies=[Depends(csrf_protect)])
    def decide_conflict(conflict_id: int, request: Request, decision: str = Form(...),
                        db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        """Record the manager's decision on one conflict and apply it where a rule allows."""
        from datetime import datetime, timezone

        from app.sync_apply_writer import apply_op
        from app.sync_change_log import SyncLogError
        from app.sync_conflict_decisions import apply_decision
        try:
            apply_decision(db, conflict_id, decision=decision, decided_by=admin.username, apply_op=apply_op,
                           now=datetime.now(timezone.utc))
            db.commit()
        except (SyncLogError, ValueError):
            db.rollback()
            return RedirectResponse("/sync/conflicts?error=decision", status_code=303)
        return RedirectResponse("/sync/conflicts", status_code=303)

    return router


def register_sync_routes(app, templates, *, enabled: bool, role: str) -> bool:
    """Register the sync routes only when enabled. Returns whether anything was registered."""
    if not enabled:
        return False
    app.include_router(sync_status_router(templates, role=role))
    return True
