# ruff: noqa: B008
"""Step 2 page (mockup B-m1b): the sync-now button and the automatic-sync status, on a SECONDARY device only.

GET /sync/now shows the page, POST /sync/now (session + CSRF) runs one sync. Roles: system admin and assistant manager
(writer default from 'admin/assistant as designed'; finance is refused). These are ordinary session routes, never device routes,
and the sync-only LAN gate does not list them. No value from a change row is ever shown, only a count."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_attendance_write
from app.models import AdminAccount, AuditLog
from app.sync_auto import CAIRO, SyncRunner, serves_auto_sync

# require_attendance_write is the existing bundle system_admin + assistant_manager (finance refused). It is reused only for its role set,
# so the pinned dependencies.py and the static role matrix stay unchanged.


def _clock(value):
    if value is None:
        return None
    return value.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M")


def sync_now_router(templates, runner: SyncRunner):
    router = APIRouter()

    @router.get("/sync/now")
    def page(request: Request, admin: AdminAccount = Depends(require_attendance_write)):
        snap = runner.snapshot()
        message = request.session.pop("sync_now_result", None)
        response = templates.TemplateResponse(request=request, name="sync_now.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), last_ok=_clock(snap["last_ok"]),
            last_kind=snap["last_kind"], unsent=snap["unsent"], next_run=_clock(snap["next_run"]),
            pressed=message if message in ("applied", "partial", "network", "attention", "setup", "busy") else None))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.post("/sync/now/refresh", dependencies=[Depends(csrf_protect)])
    def refresh(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_attendance_write)):
        """The button that clears the permission-definition banner: send pending work, then pull everything again."""
        db.add(AuditLog(actor=admin.username[:80], action="sync_scope_refresh_pressed", entity_type="sync_device",
                        entity_id="self"))
        db.commit()
        request.session["sync_now_result"] = runner.refresh_scope()
        return RedirectResponse("/sync/now", status_code=303)

    @router.post("/sync/now", dependencies=[Depends(csrf_protect)])
    def press(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_attendance_write)):
        db.add(AuditLog(actor=admin.username[:80], action="sync_now_pressed", entity_type="sync_device", entity_id="self"))
        db.commit()
        request.session["sync_now_result"] = runner.run_once()
        return RedirectResponse("/sync/now", status_code=303)

    return router


def register_sync_now_routes(app, templates, settings, runner: SyncRunner) -> bool:
    """Only a secondary device with sync enabled has these routes."""
    if not serves_auto_sync(settings):
        return False
    app.include_router(sync_now_router(templates, runner))
    return True
