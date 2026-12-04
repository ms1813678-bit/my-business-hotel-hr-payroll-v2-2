"""Month view of schedule coverage (U14).

Rule (derived from the work-date rule; changeable by Mo): schedule cells are keyed by DATE, so a Saturday to Friday week that
straddles two months needs no special case. Each day counts in its own month, and month approval needs schedule cells only for
that month's days. Only weekly departments (housekeeping, reception) are asked for cells; management (no schedule) and security
(monthly roster, day 1 to month end) are not asked for weekly cells.

The two reads that depend on U1 (the cell table and the department kind) are seams, bound at integration:
  CELL_LOADER(db, department_id, start, end)   -> {employee_id: set[date]} of dates that have a schedule cell
  KIND_RESOLVER(db, department_id)             -> "weekly" | "monthly" | "none"
  EMPLOYEE_LOADER(db, department_id, start, end) -> list[int] active employee ids of the department in the month
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

WEEKLY, MONTHLY, NONE = "weekly", "monthly", "none"


def month_days(month_start: date, month_end: date) -> list[date]:
    if month_end < month_start:
        raise ValueError("month_end before month_start")
    return [month_start + timedelta(days=n) for n in range((month_end - month_start).days + 1)]


def _unbound(name):
    def fail(*_a, **_k):
        raise NotImplementedError(f"{name} is bound to the U1 schedule tables at integration")
    return fail


CELL_LOADER: Callable = _unbound("CELL_LOADER")
KIND_RESOLVER: Callable = _unbound("KIND_RESOLVER")
EMPLOYEE_LOADER: Callable = _unbound("EMPLOYEE_LOADER")


def schedule_days_for_month(db, department_id: int, month_start: date, month_end: date, *, cell_loader=None,
                            kind_resolver=None) -> dict[int, set[date]]:
    """Per employee, the dates inside [month_start, month_end] that have a schedule cell. Cells of the straddling week that fall
    in the neighbouring month are ignored. Empty for management and security."""
    kind = (kind_resolver or KIND_RESOLVER)(db, department_id)
    if kind != WEEKLY:
        return {}
    inside = set(month_days(month_start, month_end))
    cells = (cell_loader or CELL_LOADER)(db, department_id, month_start, month_end)
    return {employee_id: set(dates) & inside for employee_id, dates in cells.items()}


def missing_schedule_days(db, department_id: int, month_start: date, month_end: date, *, cell_loader=None,
                          kind_resolver=None, employee_loader=None) -> dict[int, list[date]]:
    """Per weekly-department employee, the month's dates with no schedule cell, sorted. Employees with nothing missing are left
    out. Empty for management and security."""
    kind = (kind_resolver or KIND_RESOLVER)(db, department_id)
    if kind != WEEKLY:
        return {}
    covered = schedule_days_for_month(db, department_id, month_start, month_end, cell_loader=cell_loader,
                                      kind_resolver=lambda *_: kind)
    days = month_days(month_start, month_end)
    missing = {}
    for employee_id in (employee_loader or EMPLOYEE_LOADER)(db, department_id, month_start, month_end):
        gaps = [d for d in days if d not in covered.get(employee_id, set())]
        if gaps:
            missing[employee_id] = gaps
    return missing
