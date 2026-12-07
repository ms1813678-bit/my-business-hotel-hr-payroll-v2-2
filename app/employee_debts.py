"""Leaver debt (item 4). A leaver's unpaid advance parts are all deducted in his last payroll item; what the dues could not cover
(the item's carried_out_amount) becomes a debt when that run closes. The settlement stays open while any debt is open.
WRITER DEFAULTS: cash or bank transfer, recorded by the HR manager or finance; no write-off; no cap on the final deduction."""
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, EmployeeDebt, EmployeeDebtPayment, PayrollItem, utcnow

from app.payment_methods import PAYMENT_METHODS as METHODS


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
        made += 1
    return made


def drop_debts_for_reopened_run(db: Session, run_id: int, actor: str) -> None:
    """A reopened run drops its unpaid debts (they are rebuilt at the next close); a debt that already has a payment blocks the reopen."""
    debts = db.scalars(select(EmployeeDebt).join(PayrollItem, PayrollItem.id == EmployeeDebt.payroll_item_id)
                       .where(PayrollItem.payroll_run_id == run_id).with_for_update()).all()
    for debt in debts:
        if paid_total(db, debt.id) > 0:
            raise ValueError("A debt of this month already has a payment recorded; the month cannot be reopened.")
    for debt in debts:
        db.add(AuditLog(actor=actor, action="employee_debt_removed_on_reopen", entity_type="employee_debt", entity_id=str(debt.id),
                        old_value=str(debt.amount), new_value=None, reason="Payroll run reopened; the debt is rebuilt when it closes again."))
        db.delete(debt)


def paid_total(db: Session, debt_id: int) -> Decimal:
    return _money(db.scalar(select(func.coalesce(func.sum(EmployeeDebtPayment.amount), 0)).where(EmployeeDebtPayment.debt_id == debt_id)) or 0)


def remaining(db: Session, debt: EmployeeDebt) -> Decimal:
    return _money(Decimal(debt.amount) - paid_total(db, debt.id))


def record_debt_payment(db: Session, debt_id: int, amount, method: str, actor: str, reference: str | None = None) -> EmployeeDebtPayment:
    debt = db.scalar(select(EmployeeDebt).where(EmployeeDebt.id == debt_id).with_for_update())
    if debt is None:
        raise ValueError("Debt not found.")
    if debt.status != "open":
        raise ValueError("This debt is already paid.")
    if method not in METHODS:
        raise ValueError("Payment method must be one of: cash, bank transfer, wallet, WeChat.")
    amount = _money(amount)
    if amount <= 0:
        raise ValueError("The payment amount must be positive.")
    left = remaining(db, debt)
    if amount > left:
        raise ValueError(f"The payment is more than the remaining debt ({left}).")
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
    """The settlement is not finalized until every debt of the employee is paid."""
    return db.scalar(select(func.count(EmployeeDebt.id)).where(EmployeeDebt.employee_id == employee_id, EmployeeDebt.status == "open")) == 0
