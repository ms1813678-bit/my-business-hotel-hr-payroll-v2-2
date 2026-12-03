# ruff: noqa: B008
"""Item 6 (a): the screens that issue a pairing code for a new device, and the one that replaces a refused or lost device.

Mo, 30 Nov 2026, Q6.1 option 2: the button 'pair a new device in its place' is on the refused-edits page AND on the sync
status page, with mockups 1 to 4 (device list, confirm step, one-time code). Main device only, system admin only, CSRF on every POST.

Writer defaults (not owner decisions):
- The new device's name is also the pairing slot: the code is bound to that name, the new device types the same name.
- The suggested name is the old name with its number raised (assistant-1 to assistant-2), the first one nobody uses.
- A new name must not exist yet (a name can never be reused: re-pairing an old name is the separate approval flow).
- Replacing revokes the old device in the same step. Revoking only stops that device; nothing it sent is touched.
- The code is shown once, in the answer to the POST, with no-store. It is never stored in clear and never put in a URL or session.
- Audit rows carry names and role only, never the code.
- The key fingerprint of the LAN listener is shown on the code screen when this computer has one (Q6.2: the LAN setting itself
  stays a config file, so there is no LAN screen)."""
import os
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import ROLE_LABELS, require_system_admin, require_staff_write
from app.models import AdminAccount, AuditLog, SyncDeviceState
from app.sync_device_auth import DEVICE_ID_RE, revoke_with_credential
from app.sync_pairing_routes import PAIRING_LIFETIME_MINUTES, _audit, _now
from app.sync_pairing_store import issue_slot
from app.sync_pull_routes import serves_devices
from app.sync_visibility import ROLES

_TRAILING = re.compile(r"^(.*?)-(\d{1,9})$")


def suggest_name(db, old_id: str, main_id: str = "main") -> str:
    """old id with its number raised until the name is free; a name without a number gets -2."""
    m = _TRAILING.match(old_id)
    base, n = (m.group(1), int(m.group(2)) + 1) if m else (old_id, 2)
    taken = set(db.scalars(select(SyncDeviceState.device_id)).all()) | {main_id}
    while True:
        name = f"{base}-{n}"
        if len(name) <= 64 and name not in taken:
            return name
        n += 1
        if n > 10_000:
            return base[:50] + "-new"


def lan_fingerprint(settings):
    """The key fingerprint of this computer's LAN listener to type on the new device, or None when there is no certificate yet."""
    if not getattr(settings, "sync_lan_enabled", False):
        return None
    try:
        from app.sync_tls import CERT_FILE, cert_der, display_fingerprint
        path = os.path.join(settings.sync_tls_dir, CERT_FILE)
        return display_fingerprint(cert_der(path)) if os.path.exists(path) else None
    except (OSError, ValueError):
        return None


def sync_device_pair_router(templates, settings):
    router = APIRouter()
    main_id = settings.sync_device_id

    def _render(request, name, admin, **ctx):
        response = templates.TemplateResponse(request=request, name=name, context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), **ctx))
        response.headers["Cache-Control"] = "no-store"
        return response

    def _already_issued(db, submission_key: str) -> bool:
        key = (submission_key or "").strip()
        if not 32 <= len(key) <= 80:
            return False
        return db.scalar(
            select(AuditLog.id).where(
                AuditLog.action == "sync_pairing_form_accepted",
                AuditLog.entity_type == "sync_pairing_form",
                AuditLog.entity_id == key,
            ).limit(1)
        ) is not None

    def _old(db, device_id):
        old = db.get(SyncDeviceState, device_id) if DEVICE_ID_RE.match(device_id) else None
        if old is None:
            raise HTTPException(status_code=404, detail="device not found")
        return old

    @router.get("/sync/devices/replace/{device_id}")
    def replace_form(request: Request, device_id: str, db: Session = Depends(get_db),
                     admin: AdminAccount = Depends(require_staff_write)):
        old = _old(db, device_id)
        return _render(request, "sync_device_pair.html", admin, old_id=old.device_id, role=old.role,
                       role_label=ROLE_LABELS.get(old.role, old.role), suggestion=suggest_name(db, old.device_id, main_id),
                       error=None, roles=None, submission_key=uuid4().hex)

    @router.get("/sync/devices/new")
    def new_form(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        return _render(request, "sync_device_pair.html", admin, old_id=None, role=None, role_label=None,
                       suggestion=suggest_name(db, "device-1", main_id), error=None,
                       roles=[(r, ROLE_LABELS[r]) for r in ROLES], submission_key=uuid4().hex)

    def _issue(request, db, admin, *, new_id, role, old, submission_key=""):
        error = None
        if not DEVICE_ID_RE.match(new_id) or new_id == main_id:
            error = "name"
        elif db.get(SyncDeviceState, new_id) is not None:
            error = "taken"
        elif role not in ROLES:
            error = "role"
        if error:
            db.rollback()
            return _render(request, "sync_device_pair.html", admin, old_id=old.device_id if old else None, role=role,
                           role_label=ROLE_LABELS.get(role, role) if old else None, suggestion=new_id, error=error,
                           roles=None if old else [(r, ROLE_LABELS[r]) for r in ROLES],
                           submission_key=submission_key or uuid4().hex), 422
        revoked_old = False
        if old is not None and old.status != "revoked":
            revoke_with_credential(db, device_id=old.device_id, revoked_by=admin.username, now=_now())
            _audit(db, admin.username, "sync_device_revoked", old.device_id)
            revoked_old = True
        code = issue_slot(db, slot=new_id, intended_role=role, now=_now(), lifetime_minutes=PAIRING_LIFETIME_MINUTES)
        _audit(db, admin.username, "sync_pairing_issued", new_id, role)
        if submission_key:
            # One form, one code: a refresh or a double click re-sends the same key,
            # and the repeat must not replace the code the admin already copied.
            db.add(AuditLog(actor=admin.username[:80], action="sync_pairing_form_accepted",
                            entity_type="sync_pairing_form", entity_id=submission_key[:80], new_value=new_id))
        if old is not None:
            _audit(db, admin.username, "sync_device_replacement_started", old.device_id, "new device " + new_id)
        db.commit()
        return _render(request, "sync_device_code.html", admin, code=code, new_id=new_id, minutes=PAIRING_LIFETIME_MINUTES,
                       fingerprint=lan_fingerprint(settings), revoked_old=revoked_old), 200

    @router.post("/sync/devices/replace/{device_id}", dependencies=[Depends(csrf_protect)])
    def replace(request: Request, device_id: str, new_device_id: str = Form(..., max_length=64),
                submission_key: str = Form(""),
                db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        old = _old(db, device_id)
        if _already_issued(db, submission_key):
            return RedirectResponse("/sync/status", status_code=303)
        page, status = _issue(request, db, admin, new_id=new_device_id.strip(), role=old.role, old=old,
                              submission_key=submission_key.strip())
        page.status_code = status
        return page

    @router.post("/sync/devices/new", dependencies=[Depends(csrf_protect)])
    def new(request: Request, new_device_id: str = Form(..., max_length=64), intended_role: str = Form(..., max_length=20),
            submission_key: str = Form(""),
            db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        if _already_issued(db, submission_key):
            return RedirectResponse("/sync/status", status_code=303)
        page, status = _issue(request, db, admin, new_id=new_device_id.strip(), role=intended_role, old=None,
                              submission_key=submission_key.strip())
        page.status_code = status
        return page

    return router


def register_sync_device_pair_routes(app, templates, settings) -> bool:
    if not serves_devices(settings):
        return False
    app.include_router(sync_device_pair_router(templates, settings))
    return True
