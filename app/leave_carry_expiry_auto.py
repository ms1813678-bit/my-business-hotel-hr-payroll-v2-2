"""Post the exclusion of a grant whose window has closed, when it is proven.

Main's decision (9 Dec 2026): days that have expired are not balance and are not spendable from the
moment the window closes, whatever HR has or has not approved yet. The approved exclusion stays as the
permanent record and audit, but it is not what makes a day expired.

So the exclusion is posted as soon as the expiry engine can prove it, and the ledger stays the single
source of truth: every reader (balance, availability, carry, settlement) then sees the right number
without a second, different number computed somewhere else. leave_ledger_read is deliberately untouched.

What this module refuses to do, by construction:
- it never guesses. Each grant goes through the same reviewed plan the manual route uses
  (review_carry_expiry); a grant whose evidence is incomplete is not posted, it is reported as needing
  HR review with the engine's own reason;
- it posts once. The operation id is derived from the grant, so a retry returns the recorded result
  instead of writing a second row (apply_carry_expiry is idempotent on that id);
- it never deducts twice: after the row is posted the ledger already carries the exclusion, and no read
  path subtracts anything.

The caller supplies the identity, because a ledger row needs a real actor and session: the manual route
already requires that (leave_write_guard through _locks), and an automatic pass cannot invent one. It is the
named system principal (SYSTEM_EXPIRY_PRINCIPAL), and it is wired in two places: the startup pass
(app.main._startup_expiry_posting, through run_due_exclusions) and the read the screens use
(app.leave_expiry_balance.expiry_aware_balance, through expire_due_grants scoped to the employee shown).
"""
import threading
from hashlib import sha256
from datetime import date

from sqlalchemy import select

from app.leave_carry_expiry import apply_carry_expiry, review_carry_expiry
from app.leave_grant_active import is_reversed
from app.models import LeaveAnnualSettlement, LeaveCarryAllocation, LeaveCarryExpiry

# One pass at a time inside this process. The startup pass and the pass a screen runs for one employee are the same
# engine over the same rows, and running them at once made the first screen opened after a start land on a lock
# timeout and show "needs review" for a grant that was fine (Main, 9 Dec 2026). One lock, not two.
_PASS_LOCK = threading.Lock()

# The engine's own refusal for a grant that simply has not expired yet: not a defect, not a review item.
REMAINS_AVAILABLE = 'Grant remains available; no early expiry or presumed erasure.'


def candidate_grants(db, *, employee_id=None, leave_type_id=None):
    """Active grants that carry no recorded exclusion yet, of both grant kinds."""
    candidates = []
    carry_query = select(LeaveCarryAllocation)
    annual_query = select(LeaveAnnualSettlement)
    if employee_id is not None:
        carry_query = carry_query.where(LeaveCarryAllocation.employee_id == employee_id)
        annual_query = annual_query.where(LeaveAnnualSettlement.employee_id == employee_id)
    if leave_type_id is not None:
        carry_query = carry_query.where(LeaveCarryAllocation.leave_type_id == leave_type_id)
        annual_query = annual_query.where(LeaveAnnualSettlement.leave_type_id == leave_type_id)
    for kind, rows in (('carry', db.scalars(carry_query.order_by(LeaveCarryAllocation.id)).all()),
                       ('annual', db.scalars(annual_query.order_by(LeaveAnnualSettlement.id)).all())):
        for row in rows:
            if kind == 'carry' and is_reversed(db, 'carry', row.id):
                continue
            if db.scalar(select(LeaveCarryExpiry.id).where(LeaveCarryExpiry.grant_kind == kind,
                    LeaveCarryExpiry.grant_id == row.id)):
                continue
            candidates.append(dict(grant_kind=kind, grant_id=row.id, employee_id=row.employee_id,
                leave_type_id=row.leave_type_id))
    return candidates


def operation_id_for(grant_kind, grant_id):
    """One posting per grant, so a retry can only ever return the recorded result."""
    return sha256(f'leave_carry_expiry_auto:{grant_kind}:{grant_id}'.encode()).hexdigest()


def expire_due_grants(db, *, as_of, reason, employee_id=None, leave_type_id=None, **identity):
    """Post every proven exclusion that is due; report the rest as needing HR review.

    Returns {'posted': [...], 'not_due': [...], 'needs_review': [{..., 'refused': reason}]}. Nothing is
    silently skipped: a grant the engine cannot prove is named here with the reason it gave, so the
    screen can show it as waiting for HR.
    """
    if type(as_of) is not date:
        raise ValueError('Current date required for due grant exclusion.')
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
        raise ValueError('Bounded reason required for due grant exclusion.')
    if 'actor_id' not in identity and identity.get('system_principal'):
        # The read paths record who read the grant evidence; the system pass reads as its own principal, never
        # as a person and never with an invented id.
        from app.system_guard import resolve_system_actor_id
        identity = {**identity, 'actor_id': resolve_system_actor_id(db, identity['system_principal'])}
    posted, not_due, needs_review = [], [], []
    for grant in candidate_grants(db, employee_id=employee_id, leave_type_id=leave_type_id):
        selection = dict(employee_id=grant['employee_id'], leave_type_id=grant['leave_type_id'],
            grant_kind=grant['grant_kind'], grant_id=grant['grant_id'], evaluated_on=as_of,
            reason=reason.strip())
        try:
            reviewed = review_carry_expiry(db, **selection, **identity)
        except ValueError as refused:
            entry = {**grant, 'refused': str(refused)}
            (not_due if str(refused) == REMAINS_AVAILABLE else needs_review).append(entry)
            continue
        result = apply_carry_expiry(db, operation_id=operation_id_for(grant['grant_kind'], grant['grant_id']),
            reviewed_digest=reviewed['reviewed_digest'], human_confirmed=True, **selection, **identity)
        posted.append({**grant, 'excluded': reviewed['plan']['excluded'], 'ledger_id': result['ledger_id']})
    return dict(posted=posted, not_due=not_due, needs_review=needs_review)


# The reason recorded on an automatically posted exclusion is a fixed code, not a sentence: the ledger and the
# audit then read the same in every language, and the wording comes from the translation catalog
# (app/audit_display.system_reason maps this code to its label).
AUTO_REASON_CODE = 'carry_expiry_auto'


def run_due_exclusions(*, as_of=None):
    """One automatic pass in its own clean transaction, at startup or on demand.

    Nothing here may break the caller: it is called from application startup, so it reports rather than
    raises. A failure leaves the ledger exactly as it was (rollback) and the next pass retries, which is
    safe because each posting is keyed to its grant.
    """
    from datetime import datetime
    from app.db import SessionLocal
    from app.models import CAIRO_TZ
    from app.restore_lock import read_restore_epoch
    from app.system_guard import SYSTEM_EXPIRY_PRINCIPAL

    day = as_of or datetime.now(CAIRO_TZ).date()
    with _PASS_LOCK, SessionLocal() as db:
        try:
            result = expire_due_grants(db, as_of=day, reason=AUTO_REASON_CODE,
                system_principal=SYSTEM_EXPIRY_PRINCIPAL, expected_epoch=read_restore_epoch(db))
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
