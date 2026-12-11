"""Leaver debt (item 4). A leaver's unpaid advance parts are all deducted in his last payroll item; what the dues could not cover
(the item's carried_out_amount) becomes a debt when that run closes. The settlement stays open while any debt is open.
WRITER DEFAULTS: cash or bank transfer, recorded by the HR manager or finance; no write-off; no cap on the final deduction."""
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, EmployeeDebt, EmployeeDebtPayment, PayrollItem, utcnow

from app.payment_methods import PAYMENT_METHODS as METHODS


class DebtError(ValueError):
    """A debt refusal that carries the code the screen reports.

    The route matched the English text with startswith to find the over-remaining refusal, so the sentence was the
    decision: changing one word would have sent the employee to a different branch. The code travels with the refusal
    now and the sentence is only what the page prints (reviewer, 11 Dec 2026).
    """

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def _money(v) -> Decimal:
    """Money rounded the one way this codebase rounds money: half up, like app.payroll_math.money.

    It used quantize's default, which is half even, so 0.125 became 0.12 here and 0.13 everywhere else
    (reviewer3 L6 on 438ce82).
    """
    from app.payroll_math import money
    return money(Decimal(str(v)))


def create_debts_for_closed_run(db: Session, run, items, leaver_ids: set[int], actor: str) -> int:
    made = 0
    for item in items:
        owed = _money(item.carried_out_amount or 0)
        if item.employee_id not in leaver_ids or owed <= 0:
            continue
        if db.scalar(select(EmployeeDebt.id).where(EmployeeDebt.payroll_item_id == item.id)) is not None:
            continue
        debt = EmployeeDebt(employee_id=item.employee_id, payroll_item_id=item.id, amount=owed, created_by=actor)
        db.add(debt)
        db.flush()
        db.add(AuditLog(actor=actor, action="employee_debt_created", entity_type="employee_debt", entity_id=str(debt.id),
                        old_value=None, new_value=str(owed),
                        reason="The leaver's dues did not cover the unpaid advance parts; the rest is recorded as a debt."))
        _settle_entries_inside_the_debt(db, item, debt, owed, actor)
        made += 1
    return made


def _settle_entries_inside_the_debt(db: Session, item, debt: EmployeeDebt, owed: Decimal, actor: str) -> None:
    """Mark the entries the debt absorbed as settled by it, and name each one in the audit.

    A sanction that the pay could not take but the debt now carries is not money that vanished: it moved from the pay
    to the debt. Without this the staff-action ledger kept saying it was never deducted (review D10, 9 Dec 2026).

    The match is every approved financial entry of the employee that is neither deducted nor already settled, whether
    or not it is still attached to a run: a carried entry is detached on purpose, and matching on the run left it out
    (review of D10 and D11, 9 Dec 2026). The debt covers entries in id order, the order the pay takes them, and it
    never settles more than its own amount. The pay took what it could before the debt existed, so that part is
    skipped first; what is left of an entry is what the debt can hold. A debt that covers only part of an entry
    records the part it holds instead of leaving the whole entry looking owed (review D11, 9 Dec 2026).
    """
    from app.models import StaffAction
    capacity = _money(owed)
    entries = db.scalars(
        select(StaffAction).where(
            StaffAction.employee_id == item.employee_id,
            StaffAction.is_financial.is_(True),
            StaffAction.status == "approved",
            StaffAction.payroll_applied_at.is_(None),
            StaffAction.settled_by_debt_at.is_(None),
        ).order_by(StaffAction.id)
    ).all()
    total = _money(sum((_money(entry.amount or 0) for entry in entries), _money(0)))
    # Money the pay already took from these entries, in the same id order. What it could not take is the debt.
    taken_by_pay = _money(max(total - capacity, _money(0)))
    for entry in entries:
        amount = _money(entry.amount or 0)
        if amount <= 0:
            continue
        if taken_by_pay >= amount:
            taken_by_pay = _money(taken_by_pay - amount)
            continue
        remaining = _money(amount - taken_by_pay)
        taken_by_pay = _money(0)
        carried = min(remaining, capacity)
        if carried <= 0:
            break
        capacity = _money(capacity - carried)
        entry.settled_by_debt_amount = carried
        # Named even when the debt covers only part of it, so the debt's parts can show the money it holds instead of
        # dropping the entry and calling the whole figure an unpaid advance (review of D11, 9 Dec 2026).
        entry.debt_id = debt.id
        if carried < remaining:
            db.add(AuditLog(
                actor=actor, action="staff_action_partly_settled_by_debt", entity_type="staff_action",
                entity_id=str(entry.id), old_value=str(remaining), new_value=str(carried),
                reason=(f"Entry #{entry.id} ({entry.kind} {amount}) has {remaining} left after the pay, and debt "
                        f"#{debt.id} holds {carried} of it; the rest stays owed on the entry."),
            ))
            continue
        entry.settled_by_debt_at = utcnow()
        entry.debt_id = debt.id
        db.add(AuditLog(
            actor=actor, action="staff_action_settled_by_debt", entity_type="staff_action",
            entity_id=str(entry.id), old_value=str(carried), new_value=str(debt.id),
            reason=(f"Entry #{entry.id} ({entry.kind} {amount}) could not be deducted from the pay and is inside "
                    f"debt #{debt.id} of {_money(owed)} for employee {item.employee_id}; the debt carries it, so the "
                    f"ledger records it as settled by that debt rather than never deducted."),
        ))



def drop_debts_for_reopened_run(db: Session, run_id: int, actor: str) -> None:
    """A reopened run drops its unpaid debts (they are rebuilt at the next close); a debt that already has a payment blocks the reopen."""
    debts = db.scalars(select(EmployeeDebt).join(PayrollItem, PayrollItem.id == EmployeeDebt.payroll_item_id)
                       .where(PayrollItem.payroll_run_id == run_id).with_for_update()).all()
    for debt in debts:
        if paid_total(db, debt.id) > 0:
            # The exit exists now: the payment is reversed on the employee-debts page with a reason, and the reopen
            # works once no live payment is left (10 Dec 2026).
            raise ValueError(
                "A debt of this month already has a payment recorded, so the month cannot be reopened. Reverse that "
                "payment on the employee debts page with a written reason, then reopen the month.")
    for debt in debts:
        db.add(AuditLog(actor=actor, action="employee_debt_removed_on_reopen", entity_type="employee_debt", entity_id=str(debt.id),
                        old_value=str(debt.amount), new_value=None, reason="Payroll run reopened; the debt is rebuilt when it closes again."))
        db.delete(debt)


def paid_total(db: Session, debt_id: int) -> Decimal:
    # A reversed payment no longer counts: the debt it closed reads open again, which is what lets the month reopen
    # (10 Dec 2026).
    return _money(db.scalar(select(func.coalesce(func.sum(EmployeeDebtPayment.amount), 0)).where(
        EmployeeDebtPayment.debt_id == debt_id, EmployeeDebtPayment.reversed_at.is_(None))) or 0)


def reverse_debt_payment(db: Session, payment_id: int, actor: str, *, reason: str) -> EmployeeDebtPayment:
    """Reverse a recorded debt payment with a written reason, and reopen the debt it had closed.

    Nothing is deleted: the row keeps its amount, method and date, and says who reversed it and why. The payment stops
    counting towards what the debt has taken, so the debt goes back to open when the money no longer covers it, and the
    month it belongs to can be reopened.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A written reason is required to reverse a debt payment.")
    payment = db.scalar(select(EmployeeDebtPayment).where(EmployeeDebtPayment.id == payment_id).with_for_update())
    if payment is None:
        raise ValueError("Debt payment not found.")
    if payment.reversed_at is not None:
        raise ValueError("This debt payment is already reversed.")
    debt = db.scalar(select(EmployeeDebt).where(EmployeeDebt.id == payment.debt_id).with_for_update())
    if debt is None:
        raise DebtError("debt_absent", "Debt not found.")
    payment.reversed_at = utcnow()
    payment.reversed_by = actor
    payment.reversal_reason = reason[:300]
    db.flush()
    left = remaining(db, debt)
    if left > 0 and debt.status == "paid":
        debt.status = "open"
        debt.paid_at = None
    db.add(AuditLog(actor=actor, action="employee_debt_payment_reversed", entity_type="employee_debt",
                    entity_id=str(debt.id), old_value=str(_money(payment.amount)),
                    new_value=str(left), reason=reason))
    return payment


def remaining(db: Session, debt: EmployeeDebt) -> Decimal:
    return _money(Decimal(debt.amount) - paid_total(db, debt.id))


def record_debt_payment(db: Session, debt_id: int, amount, method: str, actor: str, reference: str | None = None) -> EmployeeDebtPayment:
    debt = db.scalar(select(EmployeeDebt).where(EmployeeDebt.id == debt_id).with_for_update())
    if debt is None:
        raise DebtError("debt_absent", "Debt not found.")
    if debt.status != "open":
        raise DebtError("debt_paid", "This debt is already paid.")
    if method not in METHODS:
        raise DebtError("debt_method", "Payment method must be one of: cash, bank transfer, wallet, WeChat.")
    amount = _money(amount)
    if amount <= 0:
        raise DebtError("debt_amount", "The payment amount must be positive.")
    left = remaining(db, debt)
    if amount > left:
        raise DebtError("debt_over", f"The payment is more than the remaining debt ({left}).")
    pay = EmployeeDebtPayment(debt_id=debt.id, amount=amount, method=method, reference=(reference or None), recorded_by=actor)
    db.add(pay)
    db.flush()
    if amount == left:
        debt.status = "paid"
        debt.paid_at = utcnow()
    db.add(AuditLog(actor=actor, action="employee_debt_payment", entity_type="employee_debt", entity_id=str(debt.id),
                    old_value=str(left), new_value=str(left - amount), reason=f"Debt payment by {method}."))
    return pay


def open_debt_total(db: Session, employee_id: int) -> Decimal:
    total = Decimal("0.00")
    for d in db.scalars(select(EmployeeDebt).where(EmployeeDebt.employee_id == employee_id, EmployeeDebt.status == "open")).all():
        total += remaining(db, d)
    return _money(total)


def settlement_can_finalize(db: Session, employee_id: int) -> bool:
    """The settlement is not finalized until every debt is paid and no entry of his is still unsettled.

    A debt was the only thing that held the settlement, so an entry the pay could not take and no debt carried - the
    shortfall Mo described on 9 Dec 2026, where the debt said 3,000 and an entry of 2,000 stayed open - let the books
    close while money was still owed. An approved financial entry that is neither deducted nor settled by a debt is
    money still owed, so it holds the settlement exactly like an open debt does.
    """
    from app.models import StaffAction
    open_debts = db.scalar(select(func.count(EmployeeDebt.id)).where(
        EmployeeDebt.employee_id == employee_id, EmployeeDebt.status == "open"))
    if open_debts:
        return False
    open_entries = db.scalar(select(func.count(StaffAction.id)).where(
        StaffAction.employee_id == employee_id,
        StaffAction.is_financial.is_(True),
        StaffAction.status == "approved",
        StaffAction.payroll_applied_at.is_(None),
        StaffAction.settled_by_debt_at.is_(None),
    ))
    return not open_entries
