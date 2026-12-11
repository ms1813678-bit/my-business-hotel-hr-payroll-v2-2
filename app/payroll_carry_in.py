"""Carried-in deductions as records: which month the money came from, and whether it still applies.

The figure on a later item's carried_in_deduction used to be a bare number. Cancelling the month it came from left the
deduction standing on the later month, still taken, and nothing could tell an applied carry from a released one. Each
carry now names its source item and its target item and keeps a state, and a released carry never applies again
(10 Dec 2026). The automatic release path is the one that matters: a cancelled month releases what it carried.
"""
from decimal import Decimal

from sqlalchemy import select

from app.models import AuditLog, EmployeeDebt, PayrollCarryIn, PayrollItem, PayrollRun, utcnow
from app.payroll_math import money

APPLIED = "applied"
RELEASED = "released"


def released_source_ids(db, employee_id: int) -> set[int]:
    return set(db.scalars(select(PayrollCarryIn.source_item_id).where(
        PayrollCarryIn.employee_id == employee_id, PayrollCarryIn.state == RELEASED)).all())


def source_of(db, employee_id: int, start):
    """(source item id, amount) for the excess this month should carry, or (None, 0).

    An excess a recorded debt already covers is not a carry (review D10), and a source whose carry was released never
    carries again: the money it stood for is no longer owed.
    """
    previous = db.execute(
        select(PayrollItem.id, PayrollItem.carried_out_amount)
        .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
        .where(PayrollItem.employee_id == employee_id, PayrollRun.period_start < start)
        .order_by(PayrollRun.period_start.desc())
        .limit(1)
    ).first()
    if previous is None:
        return None, money(Decimal("0.00"))
    item_id, carried = previous
    if db.scalar(select(EmployeeDebt.id).where(EmployeeDebt.payroll_item_id == item_id)) is not None:
        return None, money(Decimal("0.00"))
    if item_id in released_source_ids(db, employee_id):
        return None, money(Decimal("0.00"))
    amount = money(Decimal(str(carried or 0)))
    return (item_id, amount) if amount > 0 else (None, money(Decimal("0.00")))


def record_carry_in(db, item, *, created_by: str = "system"):
    """Write the carry this item takes as a record naming where it came from. Idempotent per target item."""
    amount = money(Decimal(item.carried_in_deduction or 0))
    if amount <= 0:
        return None
    existing = db.scalar(select(PayrollCarryIn).where(PayrollCarryIn.target_item_id == item.id))
    if existing is not None:
        return existing
    run = db.get(PayrollRun, item.payroll_run_id)
    if run is None:
        return None
    source_item_id, _amount = source_of(db, item.employee_id, run.period_start)
    if source_item_id is None:
        return None
    row = PayrollCarryIn(employee_id=item.employee_id, source_item_id=source_item_id, target_item_id=item.id,
                         amount=amount, state=APPLIED, created_by=created_by)
    db.add(row)
    db.flush()
    return row


def release_carry_in(db, *, source_item_id: int, reason: str, actor: str):
    """Release every applied carry out of one source item, and take it off the later month when that month is a draft.

    A later month that is already approved keeps the figure it paid, and the release says so: the money is owed back,
    which is a refund HR acts on, not a number that silently changes in a closed month. Either way the carry is
    released, so a rebuild of the later month never re-applies it.

    A reopened month is not an approved one: it is editable again, which is why the route offers the release on it. It
    used to fall through to the approved branch and only mark the carry released, so the deduction stayed on a month
    the owner was still allowed to change and the employee stayed short with no debt recorded (Grok review, 11 Dec
    2026). Reopened takes the draft path.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A written reason is required to release a carried deduction.")
    from app.payroll_workflow import recompute_payroll_item
    released = []
    for row in db.scalars(select(PayrollCarryIn).where(
            PayrollCarryIn.source_item_id == source_item_id, PayrollCarryIn.state == APPLIED)).all():
        target = db.get(PayrollItem, row.target_item_id)
        run = db.get(PayrollRun, target.payroll_run_id) if target is not None else None
        if target is not None and run is not None and run.status in {"draft", "reopened"}:
            target.carried_in_deduction = money(Decimal("0.00"))
            recompute_payroll_item(target, run)
            action = "payroll_carry_in_released"
        else:
            action = "payroll_carry_in_released_after_approval"
        # The source month's own paper said "carried to the next month 150" while the next month now says 0: a figure
        # that leaves one month and never arrives at the other (Grok review, 11 Dec 2026). The source carries nothing
        # once what it carried is released.
        source = db.get(PayrollItem, row.source_item_id)
        if source is not None and money(Decimal(source.carried_out_amount or 0)) > 0:
            source.carried_out_amount = money(Decimal("0.00"))
        row.state = RELEASED
        row.released_at = utcnow()
        row.released_by = actor
        row.release_reason = reason
        db.add(AuditLog(actor=actor, action=action, entity_type="payroll_carry_in", entity_id=str(row.id),
                        old_value=APPLIED, new_value=RELEASED, reason=reason))
        released.append(row)
    db.flush()
    return released


def release_for_cancelled_run(db, run, actor: str, reason: str):
    """A cancelled month's excess is no longer owed, so nothing it carried may still be deducted."""
    released = []
    for item in db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).all():
        released.extend(release_carry_in(db, source_item_id=item.id, reason=reason, actor=actor))
    return released
