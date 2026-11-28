# ruff: noqa: B008
"""Stage 3 of device sync: pairing endpoints and device credential check. JSON only, no screen, off by default.

Registered only when SYNC_ENABLED is true. Writer defaults (not Mo decisions): code lifetime 10 minutes, 5 wrong
tries lock the code, no token expiry (revoke instead). Test on localhost only until TLS is decided.

- POST /sync/pairing/issue            admin session + CSRF: shows a one-time code for a slot and role (once).
- POST /sync/pairing/redeem           the new device: slot, device id, code -> device token (once). Every failure
                                      gets the same 403 so the answer says nothing about why.
- GET  /sync/device/ping              device token: proves the credential, returns device id and role. No data.
- POST /sync/devices/{id}/revoke      admin session + CSRF: kill switch.
Wrong guesses at /redeem can lock a slot's code (anyone who can reach the port can do it); the administrator
issues a new code. Known limit, no per-address throttle yet.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app import sync_pairing as pairing
from app.csrf import csrf_protect
from app.db import get_db
from app.dependencies import require_system_admin
from app.models import AdminAccount, AuditLog, SyncDeviceState
from app.sync_change_log import SyncLogError
from app.sync_device_auth import (SLOT_RE, authenticate, redeem_with_credential, revoke_with_credential,
                                  check_device_id)

PAIRING_LIFETIME_MINUTES = 10   # writer default
PAIRING_MAX_FAILURES = 5        # writer default
ROLES = ("system_admin", "finance", "assistant_manager")


class RedeemBody(BaseModel):
    slot: str
    device_id: str
    code: str


def _json(data, status=200):
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


def _audit(db, actor, action, entity_id, new_value=None):
    """One audit row per administrative step. Never carries a code or a token."""
    db.add(AuditLog(actor=actor[:80], action=action, entity_type="sync_device", entity_id=entity_id[:80],
                    new_value=new_value))


async def _raw_body(request: Request) -> bytes:
    return (await request.body())[:4096]


def _now():
    return datetime.now(timezone.utc)


def require_sync_device(x_sync_device: str | None = Header(default=None),
                        authorization: str | None = Header(default=None),
                        db: Session = Depends(get_db)) -> SyncDeviceState:
    token = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else None
    state = authenticate(db, x_sync_device, token)
    if state is None:
        raise HTTPException(status_code=401, detail="unauthorized", headers={"WWW-Authenticate": "Bearer"})
    return state


def sync_pairing_router(*, main_device_id: str):
    router = APIRouter()

    @router.post("/sync/pairing/issue", dependencies=[Depends(csrf_protect)])
    def issue(slot: str = Form(...), intended_role: str = Form(...), db: Session = Depends(get_db),
              admin: AdminAccount = Depends(require_system_admin)):
        from app.sync_pairing_store import issue_slot
        if not SLOT_RE.match(slot) or intended_role not in ROLES:
            raise HTTPException(status_code=422, detail="invalid slot or role")
        code = issue_slot(db, slot=slot, intended_role=intended_role, now=_now(),
                          lifetime_minutes=PAIRING_LIFETIME_MINUTES)
        _audit(db, admin.username, "sync_pairing_issued", slot, intended_role)
        db.commit()
        return _json({"slot": slot, "role": intended_role, "code": code,
                      "expires_in_minutes": PAIRING_LIFETIME_MINUTES})

    @router.post("/sync/pairing/redeem")
    def redeem(raw: bytes = Depends(_raw_body), db: Session = Depends(get_db)):
        failed = _json({"detail": "pairing failed"}, 403)
        try:
            body = RedeemBody.model_validate_json(raw)  # a malformed body gets the same 403 as any other failure
        except ValidationError:
            return failed
        if not SLOT_RE.match(body.slot) or len(body.code) > 40:
            return failed
        try:
            check_device_id(body.device_id, reserved=(main_device_id,))
            result, token = redeem_with_credential(
                db, slot=body.slot, device_id=body.device_id, typed=body.code, now=_now(),
                max_failures=PAIRING_MAX_FAILURES, reserved=(main_device_id,))
        except (SyncLogError, pairing.PairingError):
            db.rollback()
            return failed
        if token is not None:
            _audit(db, "device:" + body.device_id, "sync_device_paired", body.device_id,
                   db.get(SyncDeviceState, body.device_id).role)
        db.commit()  # also stores the failure count of a wrong code
        if token is None:
            return failed
        state = db.get(SyncDeviceState, body.device_id)
        from app.restore_lock import read_restore_epoch
        return _json({"device_id": body.device_id, "role": state.role, "token": token,
                      "main_epoch": read_restore_epoch(db)})

    @router.get("/sync/device/ping")
    def ping(state: SyncDeviceState = Depends(require_sync_device)):
        return _json({"device_id": state.device_id, "role": state.role})

    @router.post("/sync/devices/{device_id}/revoke", dependencies=[Depends(csrf_protect)])
    def revoke(device_id: str, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_system_admin)):
        try:
            existing = db.get(SyncDeviceState, device_id)
            first = existing is not None and existing.status != "revoked"
            revoke_with_credential(db, device_id=device_id, revoked_by=admin.username, now=_now())
        except SyncLogError:
            db.rollback()
            raise HTTPException(status_code=404, detail="device not found")
        if first:
            _audit(db, admin.username, "sync_device_revoked", device_id)
        db.commit()
        return _json({"device_id": device_id, "status": "revoked"})

    return router


def register_sync_pairing_routes(app, *, enabled: bool, main_device_id: str) -> bool:
    if not enabled:
        return False
    app.include_router(sync_pairing_router(main_device_id=main_device_id))
    return True
