"""Reading the recorded «مستحق غير مصروف» lines (source: none - inherited from 8cc10bbd).

Written by hand, read as information. Nothing here pays, deducts, or adds to a balance: the module has no writer that
touches payroll, and every caller only displays what is stored.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EmployeeUnpaidAccrual


@dataclass(frozen=True)
class UnpaidAccrual:
    employee_id: int
    leave_year: int
    days: Decimal
    amount: Decimal
    reason: str
    recorded_by: str
    recorded_at: datetime

    @property
    def days_text(self) -> str:
        """The exact days, without rounding: a half day stays a half day."""
        return format(self.days.normalize(), "f")


def unpaid_accruals(db: Session, employee_id: int, year: int) -> tuple[UnpaidAccrual, ...]:
    """Every line recorded for that employee and leave year, oldest first."""
    rows = db.scalars(select(EmployeeUnpaidAccrual).where(
        EmployeeUnpaidAccrual.employee_id == employee_id,
        EmployeeUnpaidAccrual.leave_year == year,
    ).order_by(EmployeeUnpaidAccrual.id)).all()
    return tuple(
        UnpaidAccrual(row.employee_id, row.leave_year,
                      Decimal(row.days_numerator) / Decimal(row.days_denominator),
                      Decimal(row.amount), row.reason, row.recorded_by, row.recorded_at)
        for row in rows
    )


# NOT WIRED, ON PURPOSE (source: none - inherited from 85e92d10): nothing calls this function. There is no route, no screen and no button
# that reaches it, and no line is written here by payroll, by a clearance or by a report. Mo never asked for this
# feature, so it is not a gap to close - it stays in the tree so the reader can see what was written and why nothing
# depends on it. The month-review page reads the table behind it, and its section only renders when a line exists,
# so with no writer that section never appears: that is correct behaviour, not a missing screen.
def record_unpaid_accrual(db: Session, *, employee_id: int, year: int, days: Decimal, amount: Decimal,
                          reason: str, recorded_by: str) -> EmployeeUnpaidAccrual:
    """Write one line. It is information only: no balance, payroll run or clearance reads it as money.

    Unwired on purpose (see the comment above); tests call it, nothing in the app does."""
    if days <= 0:
        raise ValueError("Unpaid accrual days must be positive.")
    if amount < 0:
        raise ValueError("Unpaid accrual amount cannot be negative.")
    if not reason.strip():
        raise ValueError("An unpaid accrual needs its reason.")
    fraction = days.normalize().as_integer_ratio() if hasattr(days, "as_integer_ratio") else (int(days * 100), 100)
    row = EmployeeUnpaidAccrual(employee_id=employee_id, leave_year=year,
                                days_numerator=fraction[0], days_denominator=fraction[1],
                                amount=amount, reason=reason.strip(), recorded_by=recorded_by)
    db.add(row)
    db.flush()
    return row
