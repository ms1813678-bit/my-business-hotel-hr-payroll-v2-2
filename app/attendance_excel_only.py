"""Per-employee Excel-only attendance setting.

Mo, 2 Dec 2026 18:14 and 18:17 (relayed by Main): HR can mark chosen employees whose attendance is approved from the
department Excel only. For them: no fingerprint input, no lateness, early-leave or fingerprint deduction. Who may set
it: the HR manager and the assistant manager (Mo's yes of 18:20). A flagged person's day with no Excel entry goes to
HR review (department_file_auto). Every change writes an audit row.

ATT-1 (Main, 9 Dec 2026): the flag carries the day it took effect and the day it was cleared, so a month reads the flag
that was in force in it instead of today's row. A flag set in December must not change how November priced, and a
cleared flag keeps its history instead of deleting the row. A change that touches a month whose payroll is still open
writes an audit line on that item, because its figures have to be re-run before it is approved; a closed month never
changes.
"""
from datetime import date, timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.models import AuditLog, AttendanceExcelOnly, Employee, PayrollItem, PayrollRun

# The Excel-only flag is decided by the HR manager and the HR assistant only. Finance keeps its attendance
# access but does not set this flag (Mo through Main, 7 Dec 2026). The refusal message already said so.
ROLE_OK = ("system_admin", "assistant_manager")


class ExcelOnlyRefused(ValueError):
    pass


def _today() -> date:
    from app.open_month import today_cairo
    return today_cairo()


def _month_bounds(month: date) -> tuple[date, date]:
    start = month.replace(day=1)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return start, end


def flagged_ids(db, month: date | None = None) -> set:
    """Employees whose attendance comes from the Excel only, in that month when one is given (ATT-1).

    A month is read on its LAST day (Main, 9 Dec 2026): it is an Excel month when the flag was in force when the month
    ended - it took effect on or before that day and was not cleared on or before it. The flag describes how the
    month's attendance was kept: if it was on as the month closed, the month is an Excel month; if it was off, the
    fingerprints are the evidence. A flag switched on and cleared inside the same month therefore leaves that month on
    the fingerprints. With no month the question is the flag in force today.
    """
    query = select(AttendanceExcelOnly.employee_id)
    if month is None:
        query = query.where(AttendanceExcelOnly.cleared_on.is_(None))
    else:
        _start, end = _month_bounds(month)
        last_day = end - timedelta(days=1)
        query = query.where(or_(AttendanceExcelOnly.effective_from.is_(None),
                                AttendanceExcelOnly.effective_from <= last_day),
                            or_(AttendanceExcelOnly.cleared_on.is_(None),
                                AttendanceExcelOnly.cleared_on > last_day))
    return set(db.scalars(query).all())


def is_flagged(db, employee_id) -> bool:
    return db.scalar(select(AttendanceExcelOnly.id)
                     .where(AttendanceExcelOnly.employee_id == employee_id,
                            AttendanceExcelOnly.cleared_on.is_(None))) is not None


def _check(db, actor, employee_id):
    if actor.role not in ROLE_OK:
        raise ExcelOnlyRefused("هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.")
    if db.get(Employee, employee_id) is None:
        raise ExcelOnlyRefused("الموظف غير موجود.")


def _audit_open_month_items(db, *, employee_id: int, actor, action: str) -> int:
    """Say on every open payroll item of this employee that its figures have to be re-run (ATT-1).

    A closed month is left exactly as it was: it cannot change retroactively.
    """
    items = db.scalars(select(PayrollItem).join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
                       .where(PayrollItem.employee_id == employee_id,
                              PayrollRun.status != "closed")).all()
    for item in items:
        db.add(AuditLog(actor=actor.username, action=f"{action}_open_month", entity_type="payroll_item",
                        entity_id=str(item.id), new_value="excel_only",
                        reason=("The Excel-only attendance flag changed, so this open month's lateness figures have to "
                                "be re-run before the month is approved. Closed months never change.")))
    return len(items)


def set_flag(db, *, actor, employee_id: int, reason: str | None = None, today: date | None = None):
    _check(db, actor, employee_id)
    day = today or _today()
    row = db.scalar(select(AttendanceExcelOnly).where(AttendanceExcelOnly.employee_id == employee_id))
    if row is not None and row.cleared_on is None:
        raise ExcelOnlyRefused("هذا الموظف محدد بالفعل للحضور من الإكسل فقط.")
    if row is None:
        row = AttendanceExcelOnly(employee_id=employee_id)
        db.add(row)
    # A cleared row is re-opened instead of a second row being written: one row per employee keeps the history and the
    # unique constraint both true.
    row.set_by = actor.username
    row.effective_from = day
    row.cleared_on = None
    row.reason = (reason or "").strip() or None
    db.add(AuditLog(actor=actor.username, action="attendance_excel_only_set", entity_type="employee",
                    entity_id=str(employee_id), new_value="excel_only", reason=row.reason))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ExcelOnlyRefused("هذا الموظف محدد بالفعل للحضور من الإكسل فقط.") from None
    _audit_open_month_items(db, employee_id=employee_id, actor=actor, action="attendance_excel_only_set")
    return row


def clear_flag(db, *, actor, employee_id: int, reason: str | None = None, today: date | None = None):
    _check(db, actor, employee_id)
    row = db.scalar(select(AttendanceExcelOnly).where(AttendanceExcelOnly.employee_id == employee_id))
    if row is None or row.cleared_on is not None:
        raise ExcelOnlyRefused("هذا الموظف غير محدد للحضور من الإكسل فقط.")
    row.cleared_on = today or _today()
    db.add(AuditLog(actor=actor.username, action="attendance_excel_only_cleared", entity_type="employee",
                    entity_id=str(employee_id), old_value="excel_only", reason=(reason or "").strip() or None))
    db.flush()
    _audit_open_month_items(db, employee_id=employee_id, actor=actor, action="attendance_excel_only_cleared")
