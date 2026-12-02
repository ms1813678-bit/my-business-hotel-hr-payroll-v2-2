"""Month approval needs a returned department file for every department that had staff.

Mo, 2 Dec 2026 18:13 (relayed): attendance month approval and payroll approval are blocked, with no
override, until every department with active employees in that month has its department file
imported. A department with no employees that month is skipped. The message names the missing ones.

"Has a file covering the month": an IMPORTED clean returned-file receipt (DepartmentWorkbookPreparation) whose
stored export manifest names the department (Department.name) and whose month_start is the first day
of the period, and whose export was not invalidated.
"Active in the month": an employee service period overlapping the period (new hires and leavers count
for the days they served). The employee's current department is used (judgment call, pending Mo).
"""
from datetime import date

from sqlalchemy import String, cast, select

from app.models import (
    AuditLog, Department, DepartmentWorkbookExport, DepartmentWorkbookPreparation, Employee, EmployeeServicePeriod,
)


class MissingDepartmentFilesError(ValueError):
    """Approval blocked: departments with staff that month have no imported department file."""

    def __init__(self, departments):
        self.departments = sorted(departments)
        super().__init__("Department files missing for the month: " + ", ".join(self.departments))


def departments_with_staff(db, period_start: date, period_end: date) -> set[str]:
    """Departments an employee served in during the month, by the department history (0013).

    An employee who moved department mid-month counts for BOTH departments, for the days served in each.
    If an employee's department history cannot be read (inconsistent or incomplete), the current department
    is used instead, so the block never silently drops a staffed department.
    """
    from datetime import timedelta
    from app.attendance_workflow import _department_history_by_date
    employees = db.scalars(
        select(Employee).join(EmployeeServicePeriod, EmployeeServicePeriod.employee_id == Employee.id)
        .where(EmployeeServicePeriod.start_date <= period_end,
               (EmployeeServicePeriod.end_date.is_(None)) | (EmployeeServicePeriod.end_date >= period_start))
        .distinct()
    ).all()
    names = {d.id: d.name for d in db.scalars(select(Department)).all()}
    periods = {}
    for p in db.scalars(select(EmployeeServicePeriod).where(
            EmployeeServicePeriod.employee_id.in_([e.id for e in employees]) if employees else False)).all():
        periods.setdefault(p.employee_id, []).append(p)
    found = set()
    for employee in employees:
        try:
            history = _department_history_by_date(db, [employee], period_start, period_end)[employee.id]
        except ValueError:
            history = {}
        day = period_start
        while day <= period_end:
            served = any(p.start_date <= day and (p.end_date is None or p.end_date >= day)
                         for p in periods.get(employee.id, []))
            if served:
                found.add(names.get(history.get(day, employee.department_id)))
            day += timedelta(days=1)
    found.discard(None)
    return found


def departments_with_file(db, period_start: date) -> set[str]:
    import json
    found = set()
    rows = db.execute(
        select(DepartmentWorkbookExport.manifest_json)
        .join(DepartmentWorkbookPreparation, DepartmentWorkbookPreparation.export_id == DepartmentWorkbookExport.id)
        .join(AuditLog, (AuditLog.entity_type == 'department_workbook_preparation')
              & (AuditLog.action == 'department_file_imported')
              & (AuditLog.entity_id == cast(DepartmentWorkbookPreparation.id, String)))
        .where(DepartmentWorkbookExport.invalidated_at.is_(None))
    ).all()
    for (text,) in rows:
        try:
            manifest = json.loads(text)['manifest']
        except (ValueError, KeyError, TypeError):
            continue
        if manifest.get('month_start') == period_start.isoformat():
            found.add(manifest.get('department'))
    return found


def missing_department_files(db, period_start: date, period_end: date) -> list[str]:
    return sorted(departments_with_staff(db, period_start, period_end) - departments_with_file(db, period_start))


def require_department_files(db, period_start: date, period_end: date) -> None:
    missing = missing_department_files(db, period_start, period_end)
    if missing:
        raise MissingDepartmentFilesError(missing)
