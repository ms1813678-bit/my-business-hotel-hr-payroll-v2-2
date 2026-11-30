"""Repayment plan of a leaver's debt: how HR decided the employee will repay it (clearance print gate).

A plan is not a payment. It never changes the debt amount or its status and posts nothing. Latest plan wins; each change is an
audit row. The clearance paper may print once every open debt of the employee has a plan (or has been paid)."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, EmployeeDebt, utcnow

PLANS = ("cash_office", "bank_transfer", "deduct_later", "other")
NOTE_MAX = 200


class PlanError(ValueError):
    pass


def open_debts(db: Session, employee_id: int) -> list[EmployeeDebt]:
    return list(db.scalars(select(EmployeeDebt).where(EmployeeDebt.employee_id == employee_id, EmployeeDebt.status == "open")
                           .order_by(EmployeeDebt.id)).all())


def every_open_debt_has_plan(db: Session, employee_id: int) -> bool:
    """True only when at least one open debt exists and all open debts carry a plan. No open debt row: False (nothing to unblock)."""
    debts = open_debts(db, employee_id)
    return bool(debts) and all(d.repayment_plan for d in debts)


def plans_cover(db: Session, employee_id: int, shortfall=None) -> bool:
    """The plans settle the gate only if every open debt has a plan AND the open debts' remaining amounts reach the computed
    shortfall (compared, never added: a debt row payroll made from that shortfall is the same money). A shortfall no debt row
    covers, or an unrelated small debt next to a large shortfall, keeps the gate shut."""
    from app.employee_debts import remaining
    debts = open_debts(db, employee_id)
    if not debts or not all(d.repayment_plan for d in debts):
        return False
    need = Decimal(str(shortfall)) if shortfall is not None else Decimal("0")
    return sum((remaining(db, d) for d in debts), Decimal("0")) >= need


def set_plan(db: Session, *, employee_id: int, debt_id: int, plan: str, note: str, actor: str) -> EmployeeDebt:
    if plan not in PLANS:
        raise PlanError("طريقة السداد غير صالحة.")
    note = (note or "").strip()
    if plan == "other" and not note:
        raise PlanError("اكتب ملاحظة عند اختيار طريقة سداد أخرى.")
    if len(note) > NOTE_MAX:
        raise PlanError("الملاحظة أطول من المسموح.")
    if not actor:
        raise PlanError("اسم المسجل مطلوب.")
    debt = db.scalar(select(EmployeeDebt).where(EmployeeDebt.id == debt_id).with_for_update())
    if debt is None or debt.employee_id != employee_id:
        raise PlanError("الدين غير موجود لهذا الموظف.")
    if debt.status != "open":
        raise PlanError("هذا الدين مسدد بالفعل.")
    old = debt.repayment_plan
    debt.repayment_plan = plan
    debt.repayment_note = note or None
    debt.repayment_plan_by = actor
    debt.repayment_plan_at = utcnow()
    db.add(AuditLog(actor=actor, action="employee_debt_repayment_plan", entity_type="employee_debt", entity_id=str(debt.id),
                    old_value=old, new_value=plan, reason="HR set how the leaver will repay the debt. No amount or status change."))
    return debt
