"""What a restore would take back, shown before the administrator confirms it.

Mo, 5 Dec 2026 00:43 (through Main): before a restore the system shows the newest closed month, approved run and recorded
payment that would be lost, and requires a second explicit confirmation. The list is read from the live database at the
moment the confirmation screen opens; nothing here writes.
"""
from __future__ import annotations

from sqlalchemy import func, or_, select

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
    # A run counts when the copy would take back a step it recorded: the approval, the close, or the reopen. The
    # status filter that used to guard this row hid a reopened run entirely, because a reopen leaves the status at
    # "reopened" with an older approved_at, so the newest change to that run disappeared from the preview
    # (review, 10 Dec 2026).
    run_rows = db.execute(
        select(PayrollRun.id, PayrollRun.period_start, PayrollRun.approved_at, PayrollRun.closed_at)
        .where(or_(PayrollRun.approved_at > copy_created_at, PayrollRun.closed_at > copy_created_at))
        .order_by(PayrollRun.id.desc())
        .limit(50)
    ).all()
    run = (max(run_rows, key=lambda row: max(item for item in (row.approved_at, row.closed_at) if item is not None))
           if run_rows else None)
    reopened = db.execute(
        select(PayrollRun.id, PayrollRun.period_start, PayrollRun.reopened_at)
        .where(PayrollRun.reopened_at > copy_created_at)
        .order_by(PayrollRun.reopened_at.desc(), PayrollRun.id.desc())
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
        "reopened_run": ({"month": reopened.period_start.strftime("%Y-%m")}
                         if reopened is not None else None),
        "payment": ({"paid_on": payment.paid_at.date().isoformat(), "amount": money_text(payment.amount)}
                    if payment is not None else None),
        "anything_lost": bool(closed is not None or run is not None or reopened is not None or payment is not None),
    }
