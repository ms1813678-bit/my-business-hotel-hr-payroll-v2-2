"""Per-employee Excel-only attendance setting.

Mo, 2 Dec 2026 18:14 and 18:17 (relayed by Main): HR can mark chosen employees whose attendance is approved from the
department Excel only. For them: no fingerprint input, no lateness, early-leave or fingerprint deduction. Who may set
it: the HR manager and the assistant manager (Mo's yes of 18:20). A flagged person's day with no Excel entry goes to
HR review (department_file_auto). Every change writes an audit row.
"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import AuditLog, AttendanceExcelOnly, Employee

# The Excel-only flag is decided by the HR manager and the HR assistant only. Finance keeps its attendance
# access but does not set this flag (Mo through Main, 7 Dec 2026). The refusal message already said so.
ROLE_OK = ("system_admin", "assistant_manager")


class ExcelOnlyRefused(ValueError):
    pass


def flagged_ids(db) -> set:
    return set(db.scalars(select(AttendanceExcelOnly.employee_id)).all())


def is_flagged(db, employee_id) -> bool:
    return db.scalar(select(AttendanceExcelOnly.id).where(AttendanceExcelOnly.employee_id == employee_id)) is not None


def _check(db, actor, employee_id):
    if actor.role not in ROLE_OK:
        raise ExcelOnlyRefused("هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.")
    if db.get(Employee, employee_id) is None:
        raise ExcelOnlyRefused("الموظف غير موجود.")


def set_flag(db, *, actor, employee_id: int, reason: str | None = None):
    _check(db, actor, employee_id)
    row = AttendanceExcelOnly(employee_id=employee_id, set_by=actor.username, reason=(reason or "").strip() or None)
    db.add(row)
    db.add(AuditLog(actor=actor.username, action="attendance_excel_only_set", entity_type="employee",
                    entity_id=str(employee_id), new_value="excel_only", reason=row.reason))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ExcelOnlyRefused("هذا الموظف محدد بالفعل للحضور من الإكسل فقط.") from None
    return row


def clear_flag(db, *, actor, employee_id: int, reason: str | None = None):
    _check(db, actor, employee_id)
    row = db.scalar(select(AttendanceExcelOnly).where(AttendanceExcelOnly.employee_id == employee_id))
    if row is None:
        raise ExcelOnlyRefused("هذا الموظف غير محدد للحضور من الإكسل فقط.")
    db.add(AuditLog(actor=actor.username, action="attendance_excel_only_cleared", entity_type="employee",
                    entity_id=str(employee_id), old_value="excel_only", reason=(reason or "").strip() or None))
    db.delete(row)
    db.commit()
