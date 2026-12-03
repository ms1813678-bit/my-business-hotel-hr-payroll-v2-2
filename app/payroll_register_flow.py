"""Register workflow: HR notice to finance, finance approval/disbursed mark, payslip gate, receipt at print.

Workflow rules (implemented as specified in the task brief):
- HR sends the finance notice from inside the system once payroll is reviewed and approved.
- Finance prints the register (three signatures) and the finance manager marks it approved/disbursed;
  that mark also closes the month.
- Employee payslips can be printed only after the mark, as often as wanted. On the first print
  the user may record that the employee received the money (one of the four system methods in
  app/payment_methods.py: cash, bank transfer, wallet, WeChat).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.dependencies import ROLE_FINANCE, ROLE_SYSTEM_ADMIN
from app.models import PayrollItem, PayrollRun, utcnow
from app.payment_methods import PAYMENT_METHODS
from app.payroll_workflow import _audit, add_payroll_payment, close_payroll_run, payment_totals

# Receipt uses the same four methods as payment (Mo, 29 Nov: four methods for payment and receipt
# across the whole system), not its own pair.
RECEIPT_METHODS = PAYMENT_METHODS


class RegisterFlowError(ValueError):
    """Refused register step; the message is for logs, the route shows a fixed Arabic notice."""


def register_ready(run: PayrollRun) -> bool:
    return run.finance_ready_at is not None


def register_approved(run: PayrollRun) -> bool:
    return run.register_approved_at is not None


def send_to_finance(db: Session, run: PayrollRun, actor: str, actor_role: str) -> None:
    if actor_role not in (ROLE_SYSTEM_ADMIN, ROLE_FINANCE):
        raise RegisterFlowError("Only the HR manager sends the register to finance.")
    if run.status not in {"approved", "closed"}:
        raise RegisterFlowError("The payroll run must be approved before it goes to finance.")
    if register_approved(run):
        raise RegisterFlowError("The register is already approved.")
    old = "sent" if register_ready(run) else "not_sent"
    run.finance_ready_by = actor
    run.finance_ready_at = utcnow()
    _audit(db, actor=actor, action="payroll_register_sent_to_finance", entity_type="payroll_run",
           entity_id=str(run.id), old_value=old, new_value="sent", reason="register ready for printing")


def approve_register(db: Session, run: PayrollRun, actor: str, actor_role: str) -> None:
    """Finance manager marks the signed register approved/disbursed; the same step closes the month."""
    if actor_role != ROLE_FINANCE:
        raise RegisterFlowError("Only the finance manager marks the register approved.")
    if not register_ready(run):
        raise RegisterFlowError("HR has not sent the register to finance.")
    if register_approved(run):
        raise RegisterFlowError("The register is already approved.")
    if run.status == "approved":
        close_payroll_run(db, run, actor)
    elif run.status != "closed":
        raise RegisterFlowError("The payroll run is not in an approvable state.")
    run.register_approved_by = actor
    run.register_approved_at = utcnow()
    _audit(db, actor=actor, action="payroll_register_approved", entity_type="payroll_run",
           entity_id=str(run.id), old_value="pending", new_value="approved", reason="signed register approved and disbursed")


def payslip_allowed(run: PayrollRun) -> bool:
    return register_approved(run)


def record_receipt(db: Session, run: PayrollRun, item: PayrollItem, method: str, actor: str, today: date) -> Decimal:
    """Record the employee's remaining due as received. Returns the amount recorded."""
    if not payslip_allowed(run):
        raise RegisterFlowError("The register is not approved yet.")
    if method not in RECEIPT_METHODS:
        raise RegisterFlowError("Invalid receipt method.")
    _paid, due, _status = payment_totals(db, item)
    if due <= 0:
        raise RegisterFlowError("Nothing remains to record.")
    add_payroll_payment(db, item, amount=due, paid_date=today, method=method, reference="PAYSLIP", actor=actor)
    return due
