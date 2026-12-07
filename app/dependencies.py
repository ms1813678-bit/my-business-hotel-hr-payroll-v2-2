"""FastAPI dependencies for validating the administrator session."""

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from datetime import datetime, timezone

from app.db import get_db
from app.models import AdminAccount, AdminSession, SystemSetting
from app.restore_lock import acquire_authenticated_read_lock, read_restore_epoch
from urllib.parse import quote

ROLE_SYSTEM_ADMIN = "system_admin"
ROLE_FINANCE = "finance"
ROLE_ASSISTANT = "assistant_manager"

# A session that sits idle this long is over, whatever the cookie says. The absolute maximum stays the 8 hours in
# SessionMiddleware (app/main.py), which bounds a session that keeps being used (Main, 7 Dec 2026).
SESSION_IDLE_TIMEOUT_SECONDS = 20 * 60

ROLE_LABELS = {
    ROLE_SYSTEM_ADMIN: "مدير الموارد البشرية",
    ROLE_FINANCE: "مدير المالية",
    ROLE_ASSISTANT: "مساعد المدير",
}


def _session_ended(request: Request) -> HTTPException:
    """The answer for a request whose session is gone.

    Main, 6 Dec 2026 (batch 45 item 3): a form POST after the session ended used to land on a dead 403 page and
    lose everything the user had typed. A browser form now goes to the login page with the reason, and the path it
    came from travels in `next` so the same screen comes back after sign-in. The typed values themselves cannot
    cross a redirect — the POST body is gone once the answer is a 303 — and the login page says so plainly.
    API and scripted calls keep the 401 they already relied on.
    """
    request.session.clear()
    headers = getattr(request, "headers", None) or {}
    if getattr(request, "method", "") == "POST" and "text/html" in headers.get("accept", ""):
        target = request.url.path + (("?" + request.url.query) if request.url.query else "")
        return HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            detail="session-expired",
            headers={"Location": "/login?expired=1&next=" + quote(target, safe="")},
        )
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="الجلسة غير صالحة. يرجى تسجيل الدخول مرة أخرى.",
        headers={"WWW-Authenticate": "Session"},
    )


def get_current_admin(
    request: Request,
    db: Session = Depends(get_db),
) -> AdminAccount:
    """Resolve the session username to an existing, active account."""
    username = request.session.get("admin_username")
    if not isinstance(username, str) or not username.strip():
        raise _session_ended(request)

    # Authentication reads wait out any in-flight restore (shared advisory
    # gate): a stale cookie never resolves identity/role/session rows from
    # the half-restored window, and concurrent reads are not serialized.
    acquire_authenticated_read_lock(db)
    admin = (
        db.query(AdminAccount)
        .filter(AdminAccount.username == username.strip())
        .one_or_none()
    )
    session_version = request.session.get("admin_session_version")
    if (
        admin is None
        or not admin.active
        or not isinstance(session_version, int)
        or session_version != admin.session_version
    ):
        raise _session_ended(request)

    # The signed cookie must reference a live server-side session record;
    # deleting that record (logout, manual termination, account revocation)
    # ends the session even if the cookie itself is still validly signed.
    session_id = request.session.get("admin_session_id")
    session_row = (
        db.get(AdminSession, session_id)
        if isinstance(session_id, str) and session_id
        else None
    )
    if session_row is not None and session_row.admin_account_id == admin.id:
        now = datetime.now(timezone.utc)
        last_seen = session_row.last_seen_at
        if last_seen is not None and last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        # An idle session is refused before it is touched again: the 8-hour cookie alone lets an unattended
        # browser stay signed in all day (Main, 7 Dec 2026).
        if last_seen is not None and (now - last_seen).total_seconds() > SESSION_IDLE_TIMEOUT_SECONDS:
            db.delete(session_row)
            db.commit()
            raise _session_ended(request)
        if last_seen is None or (now - last_seen).total_seconds() > 60:
            session_row.last_seen_at = now
            db.commit()
    else:
        session_row = None
    if session_row is None:
        raise _session_ended(request)

    # An account holding a one-time reset password may only open the
    # password page (and logout) until it sets a personal password.
    if getattr(admin, "must_change_password", False):
        path = request.url.path
        allowed = path in ("/settings/password", "/logout") or path.startswith(("/static/", "/i18n/"))
        if not allowed:
            if "text/html" in request.headers.get("accept", ""):
                raise HTTPException(
                    status_code=status.HTTP_303_SEE_OTHER,
                    detail="forced-password-change",
                    headers={"Location": "/settings/password?forced=1"},
                )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="يجب تغيير كلمة المرور المؤقتة قبل المتابعة.",
            )

    # After a backup restore, the system administrator must regenerate
    # recovery codes (invalidating any resurrected ones) before anything else.
    if admin.role == ROLE_SYSTEM_ADMIN:
        regen = db.get(SystemSetting, "post_restore_regen_required")
        if regen is not None and regen.value:
            path = request.url.path
            allowed = (
                path in ("/settings/accounts", "/settings/accounts/recovery-codes",
                          "/settings/password", "/logout")
                or path.startswith(("/static/", "/i18n/"))
            )
            if not allowed:
                if "text/html" in request.headers.get("accept", ""):
                    raise HTTPException(
                        status_code=status.HTTP_303_SEE_OTHER,
                        detail="post-restore-reconciliation",
                        headers={"Location": "/settings/accounts?error=regen_required"},
                    )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="أعد إنشاء رموز الاستعادة أولًا بعد استرجاع النسخة الاحتياطية.",
                )

    # Expose identity to templates without threading it through every context.
    request.state.admin_role = admin.role
    request.state.admin_name = admin.display_name or admin.username
    # Stamp the restore epoch observed at authentication time: a credential
    # write later in this request is refused (409) when a restore finalized
    # in between, because the numeric account ids it resolved may now belong
    # to different users in the restored database.
    request.state.restore_epoch = read_restore_epoch(db)
    # End the authentication transaction so the shared advisory gate is not
    # held for the rest of the request (a held lock would make the restore
    # route wait on its own authentication).
    db.commit()
    return admin


def require_roles(*roles: str):
    """Allow only the named roles; every other account gets a friendly 403."""

    def dependency(admin: AdminAccount = Depends(get_current_admin)) -> AdminAccount:
        if admin.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="هذا الجزء غير متاح لصلاحية حسابك.",
            )
        return admin

    return dependency


# Role bundles matching the owner's approved account split.
require_system_admin = require_roles(ROLE_SYSTEM_ADMIN)
# HR and Finance share the same write set; only the system administrator manages accounts.
# Leave and business-screen writes (the rule the leave routes rely on, recorded here because
# app/leave_operator_permissions.py stated a narrower one and was deleted on 4 Dec 2026):
# HR (system_admin) and finance write; the assistant prepares and reads reports. Mo's decision 25.
require_staff_write = require_roles(ROLE_SYSTEM_ADMIN, ROLE_FINANCE)
# Mo 4 Dec 2026 21:47 (through Main): HR alone sets the leave policy; Finance reads it and cannot change it.
require_leave_policy_read = require_roles(ROLE_SYSTEM_ADMIN, ROLE_FINANCE)
require_leave_policy_write = require_roles(ROLE_SYSTEM_ADMIN)
# Payroll screens were the first users of the HR+Finance bundle; keep the old name as an alias.
require_payroll_access = require_staff_write
require_attendance_write = require_roles(ROLE_SYSTEM_ADMIN, ROLE_FINANCE, ROLE_ASSISTANT)
# Mo through Main, 7 Dec 2026: the Excel-only attendance flag is set by the HR manager and the HR assistant
# only. Finance keeps its attendance access; it does not decide whose attendance is approved from the Excel
# alone. This is the bundle the Excel-only screen's own docstring already described.
require_excel_only_write = require_roles(ROLE_SYSTEM_ADMIN, ROLE_ASSISTANT)
require_leave_read = require_roles(ROLE_SYSTEM_ADMIN, ROLE_FINANCE, ROLE_ASSISTANT)
require_attendance_read = require_roles(ROLE_SYSTEM_ADMIN, ROLE_FINANCE, ROLE_ASSISTANT)
# Mo 4 Dec 2026 18:10/18:20 (through Main, 5 Dec): the weekly schedule screens open to HR, finance and the assistant.
# A bundle of its own so require_staff_write does not open the assistant anywhere else.
require_schedule_access = require_roles(ROLE_SYSTEM_ADMIN, ROLE_FINANCE, ROLE_ASSISTANT)
require_employee_read = require_roles(ROLE_SYSTEM_ADMIN, ROLE_FINANCE)

# A descriptive alias kept for existing route declarations.
require_admin = get_current_admin
