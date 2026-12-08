"""Reading the recorded «مستحق غير مصروف» lines (Main's queue item 5, 8 Dec 2026).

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


def record_unpaid_accrual(db: Session, *, employee_id: int, year: int, days: Decimal, amount: Decimal,
                          reason: str, recorded_by: str) -> EmployeeUnpaidAccrual:
    """Write one line. It is information only: no balance, payroll run or clearance reads it as money."""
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
