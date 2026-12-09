"""Explicit versioned leave settings. Never recalculates or selects latest."""
import json
import secrets
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select

from app.department_workbook_guard import bounded_workbook_operation
from app.write_guards import leave_write_guard
from app.leave_policy_effective import ScheduledPolicy, validate_effective_year
from app.leave_policy_preview import LeavePolicy
from app.models import AdminAccount, AdminSession, AuditLog, LeavePolicyVersion
from app.restore_lock import acquire_authenticated_read_lock, read_restore_epoch

# User defaults Nov23 16:45:27/16:45:42. Calendar confirmed18:35:51.
# A constant is not a silently active stored policy. Initialization is explicit.
# The third flag (annual_deduct_unpaid_absence) is off since Mo 4 Dec 2026 21:05: unpaid absence never reduces annual.
# Mo 4 Dec 2026 22:04 (through Main): sickness does not reduce annual, so the default no longer deducts it.
OWNER_DEFAULT_POLICY = LeavePolicy(True, True, False, False, 'calendar', 'prorated', False, (90, 180))


def canonical_policy(policy):
    if type(policy) is not LeavePolicy:
        raise TypeError('Explicit complete leave policy required.')
    # Revalidate even objects rebuilt through low-level internal construction.
    policy = LeavePolicy(**asdict(policy))
    return json.dumps(asdict(policy), sort_keys=True, separators=(',', ':'))


def policy_read_guard(db, *, actor_id=None, session_id=None, session_version=None, expected_epoch,
        system_principal=None):
    acquire_authenticated_read_lock(db)
    if read_restore_epoch(db) != expected_epoch:
        raise ValueError('Restore epoch changed.')
    if system_principal is not None:
        # Explicit system path (Main, 9 Dec 2026): a scheduled pass reads the confirmed opening source as its own
        # named principal, never by borrowing a person's session or inventing an id.
        from types import SimpleNamespace
        from app.system_guard import resolve_system_actor_id
        principal_id = resolve_system_actor_id(db, system_principal)
        return SimpleNamespace(id=principal_id, username=system_principal, role='system')
    account=db.get(AdminAccount,actor_id,populate_existing=True)
    login=db.get(AdminSession,session_id,populate_existing=True)
    if (account is None or login is None or login.admin_account_id!=account.id
            or not account.active or account.must_change_password or account.pending_credential_reset
            or account.role not in ('system_admin', 'finance') or account.session_version!=session_version):
        raise ValueError('Current authorized HR session required.')
    return account


@bounded_workbook_operation
def read_policy_version(db, *, policy_id, **identity):
    policy_read_guard(db, **identity)
    return _read_verified_policy(db,policy_id=policy_id,expected_epoch=identity['expected_epoch'])


def _read_verified_policy(db, *, policy_id, expected_epoch):
    row = db.scalar(select(LeavePolicyVersion).where(LeavePolicyVersion.id == policy_id)
        .execution_options(populate_existing=True))
    if row is None or row.restore_epoch != expected_epoch:
        raise ValueError('Explicit current-epoch policy version required.')
    if sha256(row.policy_json.encode()).hexdigest() != row.policy_sha256:
        raise ValueError('Stored policy integrity mismatch.')
    try:
        values = json.loads(row.policy_json)
        if not isinstance(values,dict):
            raise ValueError('Policy object required.')
        values['sick_alert_thresholds'] = tuple(values['sick_alert_thresholds'])
        policy = LeavePolicy(**values)
        if canonical_policy(policy) != row.policy_json:
            raise ValueError('Canonical complete policy required.')
        return policy
    except (KeyError,TypeError,AttributeError) as exc:
        raise ValueError('Malformed policy source.') from exc


@bounded_workbook_operation
def persist_policy_version(db, *, policy, reason, effective_from_year=None, **identity):
    """Caller commits. An explicit new version does not replace previous use."""
    account = leave_write_guard(db, **identity)
    if not isinstance(reason,str) or not reason.strip() or len(reason)>1000:
        raise ValueError('Explicit bounded policy review reason required.')
    effective_from_year = validate_effective_year(effective_from_year)
    serialized = canonical_policy(policy)
    digest = sha256(serialized.encode()).hexdigest()
    row = db.scalar(select(LeavePolicyVersion).where(
        LeavePolicyVersion.policy_sha256 == digest,
        LeavePolicyVersion.effective_from_year.is_(None) if effective_from_year is None
        else LeavePolicyVersion.effective_from_year == effective_from_year,
        LeavePolicyVersion.restore_epoch.is_(None) if identity['expected_epoch'] is None
        else LeavePolicyVersion.restore_epoch == identity['expected_epoch']))
    if row is not None:
        read_policy_version(db, policy_id=row.id, **identity)
        return row
    row = LeavePolicyVersion(id=secrets.token_hex(32), actor_id=account.id,
        policy_json=serialized, policy_sha256=digest, reason=reason.strip(),
        restore_epoch=identity['expected_epoch'], created_at=datetime.now(UTC),
        effective_from_year=effective_from_year)
    db.add(row)
    db.flush()
    db.add(AuditLog(actor=account.username, action='leave_policy_version_saved',
        entity_type='leave_policy_version', entity_id=row.id,
        new_value=serialized,
        reason=reason.strip() + (f' [effective_from_year={effective_from_year}]' if effective_from_year else '')))
    db.flush()
    return row


@bounded_workbook_operation
def load_policy_schedule(db, **identity):
    """Verified scheduled versions of this restore epoch: the latest-saved version per effective year (Mo, 29 Nov 2026 1:25:36, last saved wins)."""
    policy_read_guard(db, **identity)
    epoch = identity['expected_epoch']
    rows = db.scalars(select(LeavePolicyVersion).where(
        LeavePolicyVersion.effective_from_year.is_not(None),
        LeavePolicyVersion.restore_epoch.is_(None) if epoch is None else LeavePolicyVersion.restore_epoch == epoch)
        .order_by(LeavePolicyVersion.created_at, LeavePolicyVersion.id)).all()
    latest = {}
    for row in rows:
        latest[row.effective_from_year] = ScheduledPolicy(
            row.effective_from_year, read_policy_version(db, policy_id=row.id, **identity))
    return tuple(latest[year] for year in sorted(latest))


def matching_policy_id(db, *, digest, effective_from_year, expected_epoch):
    """The saved version with this exact content AND this exact effective year (None matches only unscheduled versions).

    The same content may be saved for several years; the year disambiguates, the earliest-saved row breaks any remaining tie."""
    return db.scalar(select(LeavePolicyVersion.id).where(
        LeavePolicyVersion.policy_sha256 == digest,
        LeavePolicyVersion.effective_from_year.is_(None) if effective_from_year is None
        else LeavePolicyVersion.effective_from_year == effective_from_year,
        LeavePolicyVersion.restore_epoch.is_(None) if expected_epoch is None
        else LeavePolicyVersion.restore_epoch == expected_epoch).order_by(LeavePolicyVersion.created_at, LeavePolicyVersion.id).limit(1))
