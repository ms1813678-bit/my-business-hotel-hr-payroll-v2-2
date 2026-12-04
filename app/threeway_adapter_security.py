"""Security roster adapter (U5): what the approved Security roster says about each guard on each work date.

Read-only. Shift start/end come from the ShiftPattern of the approved assignment. A Security guard with no assignment on a day
HR approved is OFF (same rule as attendance_workflow). Overnight shifts keep the date they start on. The 2-guards-12h /
3+-guards-8h rule lives in security_roster.py and is not touched here.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.models import (AuditLog, Department, Employee, EmployeeChange, EmployeeServicePeriod,
                        SecurityShiftAssignment, ShiftPattern)
from app.threeway_types import DayFacts

SOURCE = "schedule"


def _approved_dates(db, start: date, end: date) -> set[date]:
    out = set()
    for raw in db.scalars(select(AuditLog.entity_id).where(
            AuditLog.action == "security_roster_day_approved", AuditLog.entity_type == "security_roster")).all():
        try:
            day = date.fromisoformat(raw)
        except (TypeError, ValueError):
            continue
        if start <= day <= end:
            out.add(day)
    return out


def security_facts_for_month(db, start: date, end: date) -> dict[tuple[int, date], DayFacts]:
    department = db.scalar(select(Department).where(Department.name == "Security", Department.active.is_(True)))
    if department is None:
        return {}
    employees = db.scalars(select(Employee).order_by(Employee.id)).all()
    services: dict[int, list] = {}
    for row in db.scalars(select(EmployeeServicePeriod)).all():
        services.setdefault(row.employee_id, []).append(row)
    changes: dict[int, list] = {}
    for row in db.scalars(select(EmployeeChange).where(EmployeeChange.field_name == "department_id")
                          .order_by(EmployeeChange.effective_date.desc(), EmployeeChange.id.desc())).all():
        changes.setdefault(row.employee_id, []).append(row)

    def department_on(employee, day):
        dept = employee.department_id
        for change in changes.get(employee.id, []):
            if change.effective_date <= day:
                continue
            try:
                dept = int(change.old_value)
            except (TypeError, ValueError):
                return None
        return dept

    def in_service(employee, day):
        return any(p.start_date <= day and (p.end_date is None or p.end_date >= day) for p in services.get(employee.id, []))

    patterns = {p.id: p for p in db.scalars(select(ShiftPattern)).all()}
    assigned = {(a.employee_id, a.work_date): a for a in db.scalars(select(SecurityShiftAssignment).where(
        SecurityShiftAssignment.work_date >= start, SecurityShiftAssignment.work_date <= end)).all()}
    approved = _approved_dates(db, start, end)
    facts: dict[tuple[int, date], DayFacts] = {}
    day = start
    while day <= end:
        for employee in employees:
            if department_on(employee, day) != department.id:
                continue
            assignment = assigned.get((employee.id, day))
            ref = f"security-roster:{day.isoformat()}"
            if assignment is not None:
                pattern = patterns.get(assignment.shift_pattern_id)
                if pattern is not None:
                    facts[(employee.id, day)] = DayFacts(SOURCE, employee.id, day, shift_start=pattern.start_time,
                                                         shift_end=pattern.end_time, evidence_ref=ref)
            elif day in approved and in_service(employee, day):
                facts[(employee.id, day)] = DayFacts(SOURCE, employee.id, day, is_off=True, evidence_ref=ref)
        day += timedelta(days=1)
    return facts
