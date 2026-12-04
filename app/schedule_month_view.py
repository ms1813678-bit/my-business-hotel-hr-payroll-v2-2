"""Month view of schedule coverage (U14).

Rule (derived from the work-date rule; changeable by Mo): schedule cells are keyed by DATE, so a Saturday to Friday week that
straddles two months needs no special case. Each day counts in its own month, and month approval needs schedule cells only for
that month's days. Only weekly departments (housekeeping, reception) are asked for cells; management (no schedule) and security
(monthly roster, day 1 to month end) are not asked for weekly cells.

Seams. All three are bound. CELL_LOADER and EMPLOYEE_LOADER read the U1 tables; KIND_RESOLVER carries Mo's department
kinds of 4 Dec 2026 (relayed through Main): housekeeping and reception weekly, security monthly, every other department,
management included, has no schedule. Departments are recognised by name, the way the weekly export and the security
adapter do it.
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


WEEKLY_DEPARTMENTS = frozenset({"housekeeping", "reception"})
MONTHLY_DEPARTMENTS = frozenset({"security"})


def db_kind_resolver(db, department_id: int) -> str:
    """Mo's department kinds (4 Dec 2026): housekeeping and reception weekly, security monthly, every other department none."""
    from app.models import Department

    department = db.get(Department, department_id)
    if department is None:
        return NONE
    names = {(department.name or "").strip().lower(), (getattr(department, "name_en", None) or "").strip().lower()}
    if names & WEEKLY_DEPARTMENTS:
        return WEEKLY
    if names & MONTHLY_DEPARTMENTS:
        return MONTHLY
    return NONE


KIND_RESOLVER: Callable = db_kind_resolver


def db_cell_loader(db, department_id: int, start: date, end: date) -> dict[int, set[date]]:
    """U1 binding: dates with a cell in a RETURNED or APPROVED week of the department (a draft is not yet the manager's answer)."""
    from sqlalchemy import select

    from app.models import ScheduleCell, ScheduleWeek

    rows = db.execute(
        select(ScheduleCell.employee_id, ScheduleCell.work_date)
        .join(ScheduleWeek, ScheduleWeek.id == ScheduleCell.week_id)
        .where(ScheduleWeek.department_id == department_id, ScheduleWeek.status.in_(("returned", "approved")),
               ScheduleCell.work_date >= start, ScheduleCell.work_date <= end)
    ).all()
    cells: dict[int, set[date]] = {}
    for employee_id, work_date in rows:
        cells.setdefault(employee_id, set()).add(work_date)
    return cells


def db_employee_loader(db, department_id: int, start: date, end: date) -> list[int]:
    """U1 binding: active employees of the department hired on or before the month end."""
    from sqlalchemy import select

    from app.models import Employee

    return list(db.scalars(select(Employee.id).where(
        Employee.department_id == department_id, Employee.status == "active", Employee.hire_date <= end
    ).order_by(Employee.id)))


CELL_LOADER: Callable = db_cell_loader
EMPLOYEE_LOADER: Callable = db_employee_loader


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
