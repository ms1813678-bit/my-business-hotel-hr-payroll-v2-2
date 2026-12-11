"""Days whose lateness the payroll rule does not charge, named on the payroll run screen (11 Dec 2026).

The rule itself lives in `app.payroll_workflow.lateness_is_chargeable` and is called from here, never restated: a
screen with its own copy of the condition can announce a day as not charged while payroll deducts it, or announce a
deduction that payroll never takes. This module answers one question - which approved days carry a shift window and a
punch but no schedule behind the window - and counts days, never minutes, so no figure is invented.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from collections.abc import Callable

from sqlalchemy import select

from app.models import AttendanceDailyRecord, Employee
from app.payroll_workflow import lateness_is_chargeable

_LABELS = {
    "ar": {
        "sentence": ("التأخير مش محتسب لعدم وجود جدول شفتات معتمد: {employees} موظف، {days} يوم حضور معتمد. "
                     "خصم التأخير المعروض لا يشمل هذه الأيام."),
        "days": "يوم",
        "and": "، ",
    },
    "en": {
        "sentence": ("Lateness is not charged for want of an approved shift schedule: {employees} employee(s), "
                     "{days} approved attendance day(s). The lateness deduction shown does not include these days."),
        "days": "day(s)",
        "and": ", ",
    },
    "zh": {
        "sentence": ("因缺少已批准的排班表，迟到未计扣：{employees} 名员工，{days} 个已批准的考勤日。"
                     "显示的迟到扣款不包含这些日期。"),
        "days": "天",
        "and": "、",
    },
}


def _has_punch(record) -> bool:
    return any(value is not None for value in (
        record.approved_clock_in, record.approved_clock_out, record.first_clock_in, record.last_clock_out,
        record.program_clock_in, record.program_clock_out))


def uncharged_lateness(db, period_start: date, period_end: date) -> list[dict]:
    """Approved days in the period that carry a window and a punch but no schedule behind the window, per employee."""
    records = db.scalars(
        select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.work_date >= period_start,
            AttendanceDailyRecord.work_date <= period_end,
            AttendanceDailyRecord.status == "approved",
            AttendanceDailyRecord.scheduled_start_at.is_not(None),
        ).order_by(AttendanceDailyRecord.employee_id, AttendanceDailyRecord.work_date)
    ).all()
    by_employee: dict[int, list[date]] = defaultdict(list)
    for record in records:
        if not _has_punch(record) or lateness_is_chargeable(record):
            continue
        by_employee[record.employee_id].append(record.work_date)
    if not by_employee:
        return []
    employees = {employee.id: employee for employee in
                 db.scalars(select(Employee).where(Employee.id.in_(by_employee)))}
    return [{"employee": employees.get(employee_id), "dates": dates}
            for employee_id, dates in sorted(by_employee.items())]


def visibility(db, period_start: date, period_end: date, language: str,
               name_of: Callable[[Employee], str]) -> dict | None:
    """The sentence and one line per employee, in the page's language, or None when no day qualifies."""
    rows = uncharged_lateness(db, period_start, period_end)
    if not rows:
        return None
    labels = _LABELS.get(language, _LABELS["ar"])
    day_count = sum(len(row["dates"]) for row in rows)
    lines = []
    for row in rows:
        employee = row["employee"]
        who = f"{employee.code} — {name_of(employee)}" if employee is not None else "?"
        dates = labels["and"].join(day.isoformat() for day in row["dates"])
        lines.append(f"{who} · {len(row['dates'])} {labels['days']} · {dates}")
    return {
        "sentence": labels["sentence"].format(employees=len(rows), days=day_count),
        "lines": lines,
        "employee_count": len(rows),
        "day_count": day_count,
    }
