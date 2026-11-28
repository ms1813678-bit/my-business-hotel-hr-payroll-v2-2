# ruff: noqa: B008
"""Stage 1 of device sync: an admin-only status page. No data moves, nothing is read from or written to sync tables.

The router is registered only when SYNC_ENABLED is true (default false). When off, the route does not exist."""
from fastapi import APIRouter, Depends, Request

from app.csrf import get_csrf_token
from app.dependencies import require_system_admin
from app.models import AdminAccount


def sync_status_router(templates, *, role: str):
    router = APIRouter()

    @router.get("/sync/status")
    def sync_status(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        response = templates.TemplateResponse(request=request, name="sync_status.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), device_role=role,
            restore_epoch=getattr(request.state, "restore_epoch", None)))
        response.headers["Cache-Control"] = "no-store"
        return response

    return router


def register_sync_routes(app, templates, *, enabled: bool, role: str) -> bool:
    """Register the sync routes only when enabled. Returns whether anything was registered."""
    if not enabled:
        return False
    app.include_router(sync_status_router(templates, role=role))
    return True
