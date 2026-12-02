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
    rows = db.execute(
        select(Department.name).join(Employee, Employee.department_id == Department.id)
        .join(EmployeeServicePeriod, EmployeeServicePeriod.employee_id == Employee.id)
        .where(EmployeeServicePeriod.start_date <= period_end,
               (EmployeeServicePeriod.end_date.is_(None)) | (EmployeeServicePeriod.end_date >= period_start))
        .distinct()
    ).all()
    return {r[0] for r in rows}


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
