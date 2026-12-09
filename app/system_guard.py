"""The narrow write gate for a scheduled system action.

A human write goes through credential_write_guard: an active administrator, a live session, and the
credential/restore lock. That gate is unchanged. A system action has no human session and must not
borrow one, so it has its own explicit path here: a named principal from system_principals, active, and
holding exactly the purpose the action names. It takes the same credential/restore lock, so a restore
in progress still blocks it and a stale epoch still fails closed.
"""
from sqlalchemy import select

from app.models import SystemPrincipal
from app.restore_lock import _NO_EPOCH_CHECK, acquire_credential_write_lock

SYSTEM_EXPIRY_PRINCIPAL = 'system:expiry'
SYSTEM_EXPIRY_PURPOSE = 'leave_carry_expiry'


def system_write_guard(db, *, principal_name, purpose, expected_epoch=_NO_EPOCH_CHECK):
    """Return the active principal allowed to perform this one action, or refuse.

    There is no fallback: an unknown name, an inactive principal or a different purpose is refused, never
    widened to a human gate and never accepted because the caller is trusted.
    """
    acquire_credential_write_lock(db, expected_epoch=expected_epoch)
    principal = db.scalar(select(SystemPrincipal)
        .where(SystemPrincipal.name == principal_name)
        .execution_options(populate_existing=True))
    if principal is None or not principal.active or principal.purpose != purpose:
        raise ValueError('Active system principal required for this action.')
    return principal


def is_system_identity(identity):
    """A caller is a system caller only when it says so explicitly, never by accident."""
    return isinstance(identity, dict) and 'system_principal' in identity


def leave_write_actor(db, **identity):
    """One entry point for the leave write paths: human session, or named system principal.

    The human branch is the unchanged leave_write_guard. The system branch takes the narrow gate and
    returns the principal, whose name is what the audit records.
    """
    from app.write_guards import leave_write_guard
    if is_system_identity(identity):
        principal_name = identity.pop('system_principal')
        purpose = identity.pop('system_purpose', SYSTEM_EXPIRY_PURPOSE)
        return system_write_guard(db, principal_name=principal_name, purpose=purpose,
            expected_epoch=identity.get('expected_epoch', _NO_EPOCH_CHECK))
    return leave_write_guard(db, **identity)
