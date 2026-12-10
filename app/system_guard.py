"""The narrow write gate for a scheduled system action.

A human write goes through credential_write_guard: an active administrator, a live session, and the
credential/restore lock. That gate is unchanged. A system action has no human session and must not
borrow one, so it has its own explicit path here: a named principal from system_principals, active, and
holding exactly the purpose the action names. It takes the same credential/restore lock, so a restore
in progress still blocks it and a stale epoch still fails closed.
"""
from types import SimpleNamespace

from sqlalchemy import select

from app.models import SystemPrincipal
from app.restore_lock import _NO_EPOCH_CHECK, take_exclusive_credential_gate

SYSTEM_EXPIRY_PRINCIPAL = 'system:expiry'
SYSTEM_EXPIRY_PURPOSE = 'leave_carry_expiry'


def system_write_guard(db, *, principal_name, purpose, expected_epoch=_NO_EPOCH_CHECK):
    """Return the active principal allowed to perform this one action, or refuse.

    There is no fallback: an unknown name, an inactive principal or a different purpose is refused, never
    widened to a human gate and never accepted because the caller is trusted.
    """
    take_exclusive_credential_gate(db, expected_epoch=expected_epoch)
    principal = db.scalar(select(SystemPrincipal)
        .where(SystemPrincipal.name == principal_name)
        .execution_options(populate_existing=True))
    if principal is None or not principal.active or principal.purpose != purpose:
        raise ValueError('Active system principal required for this action.')
    # The write paths record actor.username on the ledger row and in the audit, so the gate returns an actor
    # shaped like the one the human guard returns: the name is the principal's name, never a person's.
    return SimpleNamespace(id=principal.id, username=principal.name, role='system', principal=principal)


def ensure_system_principal(db, *, name, purpose):
    """Create the named principal the first time a system pass has something to do.

    A fresh database holds no rows but the three the schema itself needs (Mo, 27 Nov 2026), so the principal is not
    written by a migration: it appears at first use, inside the pass's own transaction.
    """
    principal = db.scalar(select(SystemPrincipal).where(SystemPrincipal.name == name)
        .execution_options(populate_existing=True))
    if principal is None:
        principal = SystemPrincipal(name=name, purpose=purpose, active=True)
        db.add(principal)
        db.flush()
    elif not principal.active or principal.purpose != purpose:
        raise ValueError('Active system principal required for this action.')
    return principal


def resolve_system_actor_id(db, principal_name):
    """The principal's own id, for the read paths that record who read.

    A system pass reads grant evidence before it writes anything, and those reads record a reader id. Using the
    principal's own id keeps that record honest instead of borrowing a person's id or inventing one.
    """
    principal = db.scalar(select(SystemPrincipal)
        .where(SystemPrincipal.name == principal_name)
        .execution_options(populate_existing=True))
    if principal is None or not principal.active:
        raise ValueError('Active system principal required for this action.')
    return principal.id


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
