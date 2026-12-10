"""What a restore would take back, shown before the administrator confirms it.

Mo, 5 Dec 2026 00:43 (through Main): before a restore the system shows the newest closed month, approved run and recorded
payment that would be lost, and requires a second explicit confirmation. The list is read from the live database at the
moment the confirmation screen opens; nothing here writes.
"""
from __future__ import annotations

from sqlalchemy import func, select

from app.models import LeaveMonthClose, PayrollItem, PayrollPayment, PayrollRun
from app.payroll_math import money_text


def restore_loss_preview(db, *, copy_created_at) -> dict:
    """Rows newer than the copy the administrator selected.

    A row counts as lost when it was created after the copy: the restore returns the database to the copy's state, so
    anything recorded later disappears with it.
    """
    closed = db.execute(
        select(LeaveMonthClose.year, LeaveMonthClose.month)
        .where(LeaveMonthClose.closed_at > copy_created_at)
        .order_by(LeaveMonthClose.closed_at.desc(), LeaveMonthClose.id.desc())
        .limit(1)
    ).first()
    run = db.execute(
        select(PayrollRun.id, PayrollRun.period_start, PayrollRun.approved_at)
        .where(
            PayrollRun.status.in_(("approved", "closed")),
            PayrollRun.approved_at.is_not(None),
            PayrollRun.approved_at > copy_created_at,
        )
        .order_by(PayrollRun.approved_at.desc(), PayrollRun.id.desc())
        .limit(1)
    ).first()
    payment = db.execute(
        select(PayrollPayment.paid_at, PayrollPayment.amount)
        .where(
            PayrollPayment.paid_at > copy_created_at,
            PayrollPayment.superseded_by_payment_id.is_(None),
        )
        .order_by(PayrollPayment.paid_at.desc(), PayrollPayment.id.desc())
        .limit(1)
    ).first()
    employees = None
    if run is not None:
        employees = db.scalar(select(func.count(PayrollItem.id)).where(PayrollItem.payroll_run_id == run.id)) or 0
    return {
        "closed_month": f"{closed.year:04d}-{closed.month:02d}" if closed is not None else None,
        "approved_run": ({"month": run.period_start.strftime("%Y-%m"), "employees": employees}
                         if run is not None else None),
        "payment": ({"paid_on": payment.paid_at.date().isoformat(), "amount": money_text(payment.amount)}
                    if payment is not None else None),
        "anything_lost": bool(closed is not None or run is not None or payment is not None),
    }
