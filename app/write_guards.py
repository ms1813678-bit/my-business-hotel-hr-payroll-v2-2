"""Credential and restore write gates, named by the roles that may write.

Mo's rule (approved 3 Dec 2026 22:58:13, relayed by Main): on any screen, whoever can
open it can save on it. The finance manager writes leave exactly like the HR
manager. One separate rule stays narrower: department Excel files that carry leave
balances are HR only (23 Nov 2026), so the department export, return and compare
keep the HR-only gate.
"""
from sqlalchemy import select

from app.dependencies import ROLE_ASSISTANT, ROLE_FINANCE, ROLE_SYSTEM_ADMIN
from app.models import AdminAccount, AdminSession
from app.restore_lock import take_exclusive_credential_gate

# The roles each gate accepts. Keep these in step with the route bundles in
# app/dependencies.py: a screen opens under a bundle, its writes accept it.
HR_WRITE_ROLES = (ROLE_SYSTEM_ADMIN,)
LEAVE_WRITE_ROLES = (ROLE_SYSTEM_ADMIN, ROLE_FINANCE)
SCHEDULE_ROLES = (ROLE_SYSTEM_ADMIN, ROLE_FINANCE, ROLE_ASSISTANT)


def credential_write_guard(db, *, roles, actor_id, session_id, session_version, expected_epoch):
    """Exclusive credential/restore gate for a write, for the given roles.

    Takes the credential write lock first, then re-reads the account and session
    with populate_existing so a restored or rewritten row cannot pass on stale
    identity-map values.
    """
    take_exclusive_credential_gate(db, expected_epoch=expected_epoch)
    account = db.scalar(
        select(AdminAccount).where(AdminAccount.id == actor_id).execution_options(populate_existing=True)
    )
    session = db.scalar(
        select(AdminSession).where(AdminSession.id == session_id).execution_options(populate_existing=True)
    )
    if (account is None or session is None or session.admin_account_id != account.id
            or not account.active or account.must_change_password or account.pending_credential_reset
            or account.session_version != session_version or account.role not in roles):
        raise ValueError("Current authorized session required.")
    return account


def hr_write_guard(db, **identity):
    """HR only: department Excel exports, returns and compares, which carry leave balances."""
    return credential_write_guard(db, roles=HR_WRITE_ROLES, **identity)


def leave_write_guard(db, **identity):
    """HR and finance: every leave screen write behind a require_staff_write page."""
    return credential_write_guard(db, roles=LEAVE_WRITE_ROLES, **identity)


def schedule_write_guard(db, **identity):
    """HR, finance and the assistant: the weekly schedule screens (same roles as require_schedule_access)."""
    return credential_write_guard(db, roles=SCHEDULE_ROLES, **identity)
