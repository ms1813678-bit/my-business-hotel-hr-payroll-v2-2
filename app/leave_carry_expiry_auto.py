"""Mark the grant whose window has closed, so HR records the exclusion. The pass never records it.

Main's decision (9 Dec 2026): the automatic pass shows, it does not record. The carry window is HR's own decision
for each employee (leave rules, decision 17), and the reviewed manual screen is the approved decision. A pass that
posts the exclusion first takes the decision in the manager's place: the manual review can then only answer "this
grant was already excluded", so the screen turns into a button that always refuses.

So this module does exactly one thing: for every grant the expiry engine can prove, it writes a mark
(`leave_carry_expiry_due`) carrying the day the grant became due, and the screen shows that above the review button.
The exclusion itself is written by the reviewed manual route (`apply_carry_expiry`) and by nothing else.

What it refuses to do, by construction:
- it never records an exclusion, so no automatic pass touches the ledger;
- it never guesses: each grant goes through the same reviewed plan the manual route uses (review_carry_expiry); a
  grant whose evidence is incomplete is reported as needing HR review with the engine's own reason;
- it marks once per grant: the table carries a unique (grant_kind, grant_id), so a later pass refreshes the date
  instead of writing a second row;
- it never deducts twice: no read path subtracts anything here.

The identity: the review records who read the grant evidence, and an automatic pass cannot invent an actor. It is the
named system principal (SYSTEM_EXPIRY_PRINCIPAL), created the first time a pass has something to mark rather than by
a migration, so a fresh database still holds only its own three tables (Mo, 27 Nov 2026).
"""
import threading
from datetime import date, timedelta

from sqlalchemy import select

from app.leave_carry_expiry import review_carry_expiry
from app.leave_grant_active import is_reversed
from app.models import LeaveAnnualSettlement, LeaveCarryAllocation, LeaveCarryExpiry, LeaveCarryExpiryDue

# One pass at a time inside this process. The startup pass and the pass a screen runs for one employee are the same
# engine over the same rows, and running them at once made the first screen opened after a start land on a lock
# timeout and report a grant that was fine (Main, 9 Dec 2026). One lock, not two.
_PASS_LOCK = threading.Lock()

# The engine's own refusal for a grant that simply has not expired yet: not a defect, not a review item.
REMAINS_AVAILABLE = 'Grant remains available; no early expiry or presumed erasure.'

# The reason on the review plan. Nothing is stored from it: the mark carries the date, not a sentence, and the ledger
# row is written later by the manual route with the manager's own reason.
MARK_REASON = 'carry_expiry_due_mark'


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


def mark_due_grants(db, *, as_of, employee_id=None, leave_type_id=None, **identity):
    """Mark every proven due grant; report the rest as needing HR review.

    Returns {'due': [...], 'not_due': [...], 'needs_review': [{..., 'refused': reason}]}. `due` carries the day the
    grant became due and the days that would be excluded, so a screen can name both without asking the engine again.
    Nothing is silently skipped: a grant the engine cannot prove is named here with the reason it gave.
    """
    if type(as_of) is not date:
        raise ValueError('Current date required for due grant marking.')
    if 'actor_id' not in identity and identity.get('system_principal'):
        # The review records who read the grant evidence; the system pass reads as its own principal, never as a
        # person and never with an invented id.
        from app.system_guard import resolve_system_actor_id
        identity = {**identity, 'actor_id': resolve_system_actor_id(db, identity['system_principal'])}
    due, not_due, needs_review = [], [], []
    for grant in candidate_grants(db, employee_id=employee_id, leave_type_id=leave_type_id):
        selection = dict(employee_id=grant['employee_id'], leave_type_id=grant['leave_type_id'],
            grant_kind=grant['grant_kind'], grant_id=grant['grant_id'], evaluated_on=as_of,
            reason=MARK_REASON)
        try:
            reviewed = review_carry_expiry(db, **selection, **identity)
        except ValueError as refused:
            entry = {**grant, 'refused': str(refused)}
            (not_due if str(refused) == REMAINS_AVAILABLE else needs_review).append(entry)
            continue
        window_end = reviewed['plan'].get('window_end')
        due_on = date.fromisoformat(window_end) + timedelta(days=1) if window_end else as_of
        mark = db.scalar(select(LeaveCarryExpiryDue).where(
            LeaveCarryExpiryDue.grant_kind == grant['grant_kind'],
            LeaveCarryExpiryDue.grant_id == grant['grant_id']).execution_options(populate_existing=True))
        if mark is None:
            db.add(LeaveCarryExpiryDue(grant_kind=grant['grant_kind'], grant_id=grant['grant_id'],
                employee_id=grant['employee_id'], leave_type_id=grant['leave_type_id'], due_on=due_on))
        elif mark.due_on != due_on:
            mark.due_on = due_on
        # The session is created with autoflush off, and the next grant's review refuses a session with pending work, so
        # the mark is written now: one row, visible to the caller and to the screen that reads it.
        db.flush()
        due.append({**grant, 'due_on': due_on.isoformat(),
            'excluded_if_recorded': reviewed['plan']['excluded']})
    return dict(due=due, not_due=not_due, needs_review=needs_review)


def run_due_marks(*, as_of=None):
    """One automatic pass in its own clean transaction, at startup or on demand.

    Nothing here may break the caller: it is called from application startup, so it reports rather than raises. A
    failure leaves the database exactly as it was (rollback) and the next pass retries, which is safe because a mark is
    keyed to its grant.

    The named principal is created only when a pass actually has a grant to mark, so a database with no grants is not
    touched at all.
    """
    from datetime import datetime
    from app.db import SessionLocal
    from app.models import CAIRO_TZ
    from app.restore_lock import read_restore_epoch
    from app.system_guard import SYSTEM_EXPIRY_PRINCIPAL, SYSTEM_EXPIRY_PURPOSE, ensure_system_principal

    day = as_of or datetime.now(CAIRO_TZ).date()
    with _PASS_LOCK, SessionLocal() as db:
        try:
            if not candidate_grants(db):
                return dict(due=[], not_due=[], needs_review=[])
            ensure_system_principal(db, name=SYSTEM_EXPIRY_PRINCIPAL, purpose=SYSTEM_EXPIRY_PURPOSE)
            result = mark_due_grants(db, as_of=day, system_principal=SYSTEM_EXPIRY_PRINCIPAL,
                expected_epoch=read_restore_epoch(db))
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
