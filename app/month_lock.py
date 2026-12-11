"""The three month locks, in one place.

`month_lock` used to live in `app/threeway_review_store`, which imports `app.attendance_workflow`, so the writer that
needs the lock could not import it back without a cycle (11 Dec 2026). It lives here now and both callers import it,
so the rule is still written once.
"""
from sqlalchemy import select

from app.models import AttendanceMonth, LeaveMonthClose, PayrollRun


def month_lock(db, period_start, period_end):
    """The same three locks department-file handling refuses: a closed leave month, an approved payroll run, an
    approved attendance month (app/department_file_auto._locked). Empty when the month is open."""
    if db.scalar(select(LeaveMonthClose.id).where(
            LeaveMonthClose.year == period_start.year, LeaveMonthClose.month == period_start.month)):
        return "leave_month_closed"
    if db.scalar(select(PayrollRun.id).where(
            PayrollRun.period_start <= period_end, PayrollRun.period_end >= period_start,
            PayrollRun.status.in_(("approved", "closed")))):
        return "payroll_approved"
    if db.scalar(select(AttendanceMonth.id).where(
            AttendanceMonth.period_start <= period_end, AttendanceMonth.period_end >= period_start,
            AttendanceMonth.status == "approved")):
        return "attendance_month_approved"
    return ""
