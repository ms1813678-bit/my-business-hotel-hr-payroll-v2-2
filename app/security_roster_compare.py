"""Read-only comparison of approved security roster shifts vs fingerprint punches.

This module never writes to the database, never approves attendance, and never
touches payroll. It only builds a review report for the HR administrator.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select

from app.security_department import resolve_security_department
from app.attendance_reconciliation import shift_window, work_date_for_punch
from app.db import SessionLocal
from app.config import settings
from app.open_month import today_cairo
from app.models import (
    AttendancePunch,
    Employee,
    SecurityShiftAssignment,
    ShiftPattern,
)


_DATE_RE = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")


def parse_work_date_from_question(question: str, default: date | None = None) -> date:
    """Extract YYYY-MM-DD from the question, otherwise use default or today."""
    match = _DATE_RE.search(question or "")
    if match:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return default or today_cairo()


def is_security_comparison_request(question: str) -> bool:
    """Detect natural-language requests to compare security roster with punches."""
    q = " ".join((question or "").casefold().split())
    if not q:
        return False
    # Arabic, English and Chinese phrasings; matching is language-agnostic and
    # only gates the deterministic comparison, it never mutates data.
    security_terms = (
        "أمن", "الامن", "الأمن", "حراس", "حارس", "security", "guards", "guard",
        "保安", "安保",
    )
    compare_terms = (
        "قارن", "مقارنة", "مطابقة", "بصم", "بصمة", "fingerprint",
        "جدول", "وردية", "ورديات", "حضور الأمن", "حضور الامن",
        "compare", "comparison", "roster", "schedule", "shift", "shifts",
        "punch", "punches", "attendance", "mismatch",
        "对比", "比较", "排班", "班表", "班次", "打卡", "考勤", "排班表",
    )
    has_security = any(term in q for term in security_terms)
    has_compare = any(term in q for term in compare_terms)
    return has_security and has_compare


def _minutes_between(first: datetime, second: datetime) -> int:
    return int((second - first).total_seconds() // 60)


def _handover_minutes(value: int | None) -> int:
    """The handover window in minutes: the caller's value, else the configured setting (30 by default)."""
    if value is None:
        value = getattr(settings, "security_handover_minutes", 30)
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 30


def _handover_windows(shift_start_at: datetime, shift_end_at: datetime, other_windows,
                      handover_minutes: int) -> list[tuple[datetime, datetime]]:
    """The windows after every earlier shift of this employee ends that belong to that shift (SEC-2, 9 Dec 2026).

    Every qualifying shift counts, not only the most recent one: with shifts ending 07:30 and 07:50 before an 08:00
    start, a punch at 07:35 belongs to the 07:30 shift and used to stay in the evidence because only the 07:50 window
    was open. A shift that ends at this one's start, or within handover_minutes before it, hands over in that window.
    """
    if handover_minutes <= 0 or not other_windows:
        return []
    windows = []
    for start_at, end_at in other_windows:
        if (start_at, end_at) == (shift_start_at, shift_end_at):
            continue
        if end_at > shift_start_at:
            continue  # a later shift is not the one handing over
        gap = (shift_start_at - end_at).total_seconds() / 60
        if 0 <= gap <= handover_minutes:
            windows.append((end_at, end_at + timedelta(minutes=handover_minutes)))
    return windows


def compare_one_assignment(
    *,
    employee_id: int,
    employee_code: str,
    employee_name: str,
    work_date: date,
    shift_start: time,
    shift_end: time,
    shift_pattern_id: int | None,
    fingerprint_punches: list[datetime],
    margin_minutes: int = 120,
    other_assignments: list[tuple[time, time]] | None = None,
    other_shift_windows: list[tuple[datetime, datetime]] | None = None,
    handover_minutes: int | None = None,
) -> dict[str, Any]:
    """Compare one assigned security shift with fingerprint evidence for that day."""
    pattern = {"id": shift_pattern_id, "start_time": shift_start, "end_time": shift_end}
    scheduled_start, scheduled_end = shift_window(work_date, pattern)
    evidence_start = scheduled_start - timedelta(minutes=margin_minutes)
    evidence_end = scheduled_end + timedelta(minutes=margin_minutes)

    # Mo, 5 Dec 2026 (through Main, item D): clock-in is compared at minute precision, not to the exact second, so a
    # program export with HH:MM and a device export with HH:MM:SS do not send every day to manual review. The fingerprint
    # stays the primary evidence; only the seconds are dropped before comparing.
    def _to_minute(value: datetime) -> datetime:
        return value.replace(second=0, microsecond=0)

    # Both ends of the window are compared at the same minute precision as the punches (SEC-1, 9 Dec 2026). The window
    # used to be truncated only on the punch side, so a punch at 15:00:30 against a window ending 15:00 counted as inside
    # when choosing the first and last punch and as outside when the outside list was built: one punch, both answers.
    evidence_start_minute = _to_minute(evidence_start)
    evidence_end_minute = _to_minute(evidence_end)

    relevant = sorted(
        punch for punch in fingerprint_punches
        if evidence_start_minute <= _to_minute(punch) <= evidence_end_minute
    )
    unique_relevant = sorted({_to_minute(punch) for punch in relevant})

    # SEC-2 (9 Dec 2026, decision through Main): when this employee's other shift that day ends at the same moment this
    # one starts, or within handover_minutes of it, the minutes after that end are a handover window. A punch inside it
    # is the previous shift's exit, not this shift's clock-in. margin_minutes stays 120: it decides which punches have
    # anything to do with the shift at all, and lowering it would change other cases.
    shift_start_at = datetime.combine(work_date, shift_start)
    shift_end_at = datetime.combine(work_date, shift_end)
    earlier_windows = list(other_shift_windows or ())
    earlier_windows += [(datetime.combine(work_date, start), datetime.combine(work_date, end))
                        for start, end in (other_assignments or ())]
    handover_windows = _handover_windows(shift_start_at, shift_end_at, earlier_windows,
                                         _handover_minutes(handover_minutes))
    handover_punches = [punch for punch in unique_relevant
                        if any(start <= punch <= end for start, end in handover_windows)]
    mismatches: list[dict[str, Any]] = []

    base = {
        "employee_id": employee_id,
        "employee_code": employee_code,
        "employee_name": employee_name,
        "work_date": work_date.isoformat(),
        "scheduled_start": scheduled_start.isoformat(sep=" ", timespec="minutes"),
        "scheduled_end": scheduled_end.isoformat(sep=" ", timespec="minutes"),
        "shift_pattern_id": shift_pattern_id,
        "actual_punches": [item.isoformat(sep=" ", timespec="minutes") for item in unique_relevant],
    }

    if handover_punches:
        # The handover punches stay in actual_punches as the evidence they are, and are taken out of the set the shift
        # is judged on: the next shift cannot borrow the previous shift's clock-out as its arrival.
        unique_relevant = [punch for punch in unique_relevant if punch not in handover_punches]

    if len(relevant) != len(set(relevant)):
        mismatches.append({
            **base,
            "mismatch_type": "duplicate_punches",
            "difference_minutes": None,
            "detail": "توجد بصمات مكررة في نافذة الوردية.",
        })

    if not unique_relevant:
        if handover_punches:
            # Main's rule (9 Dec 2026): a visible mark is better than a silent wrong punch. The shift says it has no
            # arrival punch instead of taking the handover punch as one.
            mismatches.append({
                **base,
                "mismatch_type": "missing_arrival_punch",
                "difference_minutes": None,
                "detail": (
                    "لا توجد بصمة حضور بعد نافذة التسليم؛ البصمات الموجودة داخل النافذة تخص الوردية السابقة."
                ),
            })
            return {
                "employee_id": employee_id,
                "employee_code": employee_code,
                "employee_name": employee_name,
                "work_date": work_date,
                "status": "needs_review",
                "mismatches": mismatches,
                "first_punch": None,
                "last_punch": None,
            }
        mismatches.append({
            **base,
            "mismatch_type": "absence_despite_assigned_shift",
            "difference_minutes": None,
            "detail": "لا توجد أي بصمة رغم وجود وردية معتمدة.",
        })
        return {
            "employee_id": employee_id,
            "employee_code": employee_code,
            "employee_name": employee_name,
            "work_date": work_date,
            "status": "needs_review",
            "mismatches": mismatches,
            "first_punch": None,
            "last_punch": None,
        }

    # SEC-2(c) (9 Dec 2026): one punch at or after the shift's end can only be a departure. Taken as the arrival it made
    # the shift read as eight hours late; the mark now says what is missing instead of a number that misleads.
    if len(unique_relevant) == 1 and _to_minute(unique_relevant[0]) >= _to_minute(scheduled_end):
        mismatches.append({
            **base,
            "mismatch_type": "missing_arrival_punch",
            "difference_minutes": None,
            "detail": "لا توجد بصمة حضور؛ البصمة الوحيدة بعد نافذة التسليم هي انصراف.",
        })
        return {
            "employee_id": employee_id,
            "employee_code": employee_code,
            "employee_name": employee_name,
            "work_date": work_date,
            "status": "needs_review",
            "mismatches": mismatches,
            "first_punch": None,
            "last_punch": unique_relevant[0],
        }

    first_punch = unique_relevant[0]
    last_punch = unique_relevant[-1] if len(unique_relevant) >= 2 else None

    # Lateness is decided by the first punch alone, so a single punch still reports it.
    late_minutes = _minutes_between(scheduled_start, first_punch)
    if late_minutes > 0:
        mismatches.append({
            **base,
            "mismatch_type": "late_arrival",
            "difference_minutes": late_minutes,
            "detail": f"تأخر عن بداية الوردية بمقدار {late_minutes} دقيقة.",
        })
    if last_punch is None:
        mismatches.append({
            **base,
            "mismatch_type": "missing_departure_punch",
            "difference_minutes": None,
            "detail": "يوجد دخول بدون بصمة انصراف واضحة.",
        })
    else:
        early_minutes = _minutes_between(last_punch, scheduled_end)
        if early_minutes > 0:
            mismatches.append({
                **base,
                "mismatch_type": "early_departure",
                "difference_minutes": early_minutes,
                "detail": f"انصراف مبكر عن نهاية الوردية بمقدار {early_minutes} دقيقة.",
            })
        worked = _minutes_between(first_punch, last_punch)
        scheduled = _minutes_between(scheduled_start, scheduled_end)
        if scheduled > 0 and abs(worked - scheduled) >= 60:
            mismatches.append({
                **base,
                "mismatch_type": "unexpected_duration",
                "difference_minutes": worked - scheduled,
                "detail": (
                    f"مدة العمل الفعلية {worked} دقيقة مقابل المدة المجدولة {scheduled} دقيقة."
                ),
            })

    outside = [
        punch for punch in fingerprint_punches
        if not (evidence_start_minute <= _to_minute(punch) <= evidence_end_minute)
        and work_date_for_punch(punch, shift_start) == work_date
    ]
    if outside and unique_relevant:
        mismatches.append({
            **base,
            "mismatch_type": "wrong_shift_association",
            "difference_minutes": None,
            "detail": "توجد بصمات في نفس يوم العمل خارج نافذة الوردية المعتمدة.",
        })

    return {
        "employee_id": employee_id,
        "employee_code": employee_code,
        "employee_name": employee_name,
        "work_date": work_date,
        "status": "needs_review" if mismatches else "matched",
        "mismatches": mismatches,
        "first_punch": first_punch,
        "last_punch": last_punch,
    }


def detect_off_day_punches(
    *,
    employee_id: int,
    employee_code: str,
    employee_name: str,
    work_date: date,
    fingerprint_punches: list[datetime],
    assigned_employee_ids: set[int],
    other_shift_windows: list[tuple[datetime, datetime]] | None = None,
) -> list[dict[str, Any]]:
    """Flag fingerprint activity on a day when the guard has no approved assignment.

    A punch that sits inside another approved shift of the same guard (a night shift's morning
    exit, or an ordinary next-day shift) belongs to that shift, not to this off day.
    """
    if employee_id in assigned_employee_ids:
        return []
    windows = other_shift_windows or []
    day_punches = [
        punch for punch in fingerprint_punches
        if (punch.date() == work_date or punch.date() == work_date + timedelta(days=1))
        and not any(low <= punch <= high for low, high in windows)
    ]
    if not day_punches:
        return []
    return [{
        "employee_id": employee_id,
        "employee_code": employee_code,
        "employee_name": employee_name,
        "work_date": work_date.isoformat(),
        "scheduled_start": None,
        "scheduled_end": None,
        "shift_pattern_id": None,
        "actual_punches": [
            item.isoformat(sep=" ", timespec="minutes") for item in sorted(set(day_punches))
        ],
        "mismatch_type": "punch_on_off_day",
        "difference_minutes": None,
        "detail": "ظهرت بصمات في يوم غير مجدول لهذا الحارس (OFF).",
    }]


def build_security_fingerprint_comparison_report(
    *,
    work_date: date,
    assignments: list[dict[str, Any]],
    security_employees: list[dict[str, Any]],
    fingerprint_punches_by_employee: dict[int, list[datetime]],
    margin_minutes: int = 120,
    other_shift_windows_by_employee: dict[int, list[tuple[datetime, datetime]]] | None = None,
    earlier_shift_windows_by_employee: dict[int, list[tuple[datetime, datetime]]] | None = None,
) -> dict[str, Any]:
    """Build a full-day review report without mutating any records.

    earlier_shift_windows_by_employee carries the employee's shifts from the previous day, so a shift that hands over
    across midnight (22:00-06:00 into 06:00-14:00) is covered (SEC-2(b), 9 Dec 2026).
    """
    mismatches: list[dict[str, Any]] = []
    matched_count = 0
    assigned_ids = {item["employee_id"] for item in assignments}
    # Every shift this employee has that day, so compare_one_assignment can see the one that hands over to this shift.
    windows_by_employee: dict[int, list[tuple[time, time]]] = {}
    for item in assignments:
        windows_by_employee.setdefault(item["employee_id"], []).append((item["start_time"], item["end_time"]))

    for item in assignments:
        employee_id = item["employee_id"]
        result = compare_one_assignment(
            employee_id=employee_id,
            employee_code=item.get("employee_code") or "",
            employee_name=item.get("employee_name") or "",
            work_date=work_date,
            shift_start=item["start_time"],
            shift_end=item["end_time"],
            shift_pattern_id=item.get("shift_pattern_id"),
            fingerprint_punches=fingerprint_punches_by_employee.get(employee_id, []),
            margin_minutes=margin_minutes,
            other_assignments=[window for window in windows_by_employee.get(employee_id, [])
                               if window != (item["start_time"], item["end_time"])],
            other_shift_windows=(earlier_shift_windows_by_employee or {}).get(employee_id, []),
        )
        if result["status"] == "matched":
            matched_count += 1
        mismatches.extend(result["mismatches"])

    for employee in security_employees:
        mismatches.extend(
            detect_off_day_punches(
                employee_id=employee["id"],
                employee_code=employee.get("code") or "",
                employee_name=employee.get("full_name") or "",
                work_date=work_date,
                fingerprint_punches=fingerprint_punches_by_employee.get(employee["id"], []),
                assigned_employee_ids=assigned_ids,
                other_shift_windows=(other_shift_windows_by_employee or {}).get(employee["id"], []),
            )
        )

    return {
        "work_date": work_date.isoformat(),
        "assigned_count": len(assignments),
        "matched_count": matched_count,
        "mismatch_count": len(mismatches),
        "status": "needs_review" if mismatches else "matched",
        "mismatches": mismatches,
        "note": (
            "هذا تقرير مراجعة فقط. لم يتم اعتماد حضور أو خصم راتب أو تعديل الجدول."
        ),
    }


def load_security_fingerprint_comparison(work_date: date) -> dict[str, Any]:
    """Load approved security assignments and fingerprint punches for one work date."""
    with SessionLocal() as db:
        department = resolve_security_department(db)
        if department is None:
            return {
                "work_date": work_date.isoformat(),
                "assigned_count": 0,
                "matched_count": 0,
                "mismatch_count": 0,
                "status": "needs_review",
                "mismatches": [],
                "note": "قسم الأمن غير مُعرَّف في النظام.",
            }

        employees = db.scalars(
            select(Employee).where(
                Employee.department_id == department.id,
                Employee.status == "active",
            ).order_by(Employee.id)
        ).all()
        security_employees = [
            {"id": item.id, "code": item.code, "full_name": item.full_name}
            for item in employees
        ]
        employee_by_id = {item.id: item for item in employees}

        assignments_rows = db.scalars(
            select(SecurityShiftAssignment).where(
                SecurityShiftAssignment.work_date == work_date,
                SecurityShiftAssignment.employee_id.in_([item.id for item in employees] or [-1]),
            )
        ).all()
        patterns = {
            item.id: item
            for item in db.scalars(
                select(ShiftPattern).where(
                    ShiftPattern.department_id == department.id,
                    ShiftPattern.active.is_(True),
                )
            ).all()
        }

        assignments: list[dict[str, Any]] = []
        for row in assignments_rows:
            pattern = patterns.get(row.shift_pattern_id)
            if pattern is None:
                continue
            employee = employee_by_id.get(row.employee_id)
            if employee is None:
                continue
            assignments.append({
                "employee_id": employee.id,
                "employee_code": employee.code,
                "employee_name": employee.full_name,
                "start_time": pattern.start_time,
                "end_time": pattern.end_time,
                "shift_pattern_id": pattern.id,
            })

        window_start = datetime.combine(work_date - timedelta(days=1), time(0, 0))
        window_end = datetime.combine(work_date + timedelta(days=2), time(0, 0))
        punches = db.scalars(
            select(AttendancePunch).where(
                AttendancePunch.employee_id.in_([item.id for item in employees] or [-1]),
                AttendancePunch.punch_at.is_not(None),
                AttendancePunch.punch_at >= window_start,
                AttendancePunch.punch_at < window_end,
            ).order_by(AttendancePunch.punch_at)
        ).all()
        by_employee: dict[int, list[datetime]] = {}
        for punch in punches:
            if punch.employee_id is None or punch.punch_at is None:
                continue
            by_employee.setdefault(punch.employee_id, []).append(punch.punch_at)

        if not assignments:
            return {
                "work_date": work_date.isoformat(),
                "assigned_count": 0,
                "matched_count": 0,
                "mismatch_count": 0,
                "status": "needs_review",
                "mismatches": [],
                "note": (
                    f"لا يوجد جدول أمن معتمد لتاريخ {work_date.isoformat()}. "
                    "ارفع جدول الأمن واعتمده أولًا، ثم أعد المقارنة."
                ),
            }

        next_rows = db.scalars(
            select(SecurityShiftAssignment).where(
                SecurityShiftAssignment.work_date == work_date + timedelta(days=1),
                SecurityShiftAssignment.employee_id.in_([item.id for item in employees] or [-1]),
            )
        ).all()
        other_windows: dict[int, list[tuple[datetime, datetime]]] = {}
        for row in next_rows:
            pattern = patterns.get(row.shift_pattern_id)
            if pattern is None:
                continue
            start, end = shift_window(work_date + timedelta(days=1), pattern)
            other_windows.setdefault(row.employee_id, []).append(
                (start - timedelta(minutes=120), end + timedelta(minutes=120)))

        # SEC-2(b) (9 Dec 2026): yesterday's shifts too, so a night shift that ends on this day hands over to it.
        previous_rows = db.scalars(
            select(SecurityShiftAssignment).where(
                SecurityShiftAssignment.work_date == work_date - timedelta(days=1),
                SecurityShiftAssignment.employee_id.in_([item.id for item in employees] or [-1]),
            )
        ).all()
        earlier_windows: dict[int, list[tuple[datetime, datetime]]] = {}
        for row in previous_rows:
            pattern = patterns.get(row.shift_pattern_id)
            if pattern is None:
                continue
            start, end = shift_window(work_date - timedelta(days=1), pattern)
            earlier_windows.setdefault(row.employee_id, []).append((start, end))

        return build_security_fingerprint_comparison_report(
            work_date=work_date,
            assignments=assignments,
            security_employees=security_employees,
            fingerprint_punches_by_employee=by_employee,
            other_shift_windows_by_employee=other_windows,
            earlier_shift_windows_by_employee=earlier_windows,
        )


_TYPE_LABELS = {
    "absence_despite_assigned_shift": ("غياب رغم وجود وردية", "Absence despite an assigned shift", "已排班但缺勤"),
    "missing_departure_punch": ("نقص بصمة انصراف", "Missing departure punch", "缺少下班打卡"),
    "late_arrival": ("تأخر حضور", "Late arrival", "迟到"),
    "early_departure": ("انصراف مبكر", "Early departure", "早退"),
    "duplicate_punches": ("بصمات مكررة", "Duplicate punches", "重复打卡"),
    "unexpected_duration": ("مدة غير متوقعة", "Unexpected duration", "时长异常"),
    "wrong_shift_association": ("ارتباط وردية غير متوقع", "Unexpected shift association", "班次关联异常"),
    "punch_on_off_day": ("بصمة في يوم OFF", "Punch on an OFF day", "休息日打卡"),
    "missing_arrival_punch": ("نقص بصمة حضور", "Missing arrival punch", "缺少上班打卡"),
}


def _msg(language: str, ar: str, en: str, zh: str) -> str:
    return {"ar": ar, "en": en, "zh": zh}.get(language, ar)


def format_security_comparison_report(report: dict[str, Any], language: str = "ar") -> str:
    """Render the comparison report for the administrator; review-only wording,
    data values (codes, names, times) stay exactly as recorded."""
    lines = [
        _msg(
            language,
            f"تقرير مقارنة جدول الأمن مع البصمة لتاريخ {report.get('work_date')}.",
            f"Security roster vs fingerprint comparison report for {report.get('work_date')}.",
            f"{report.get('work_date')} 安保排班与打卡对比报告。",
        ),
        report.get("note") or "",
        _msg(
            language,
            (
                f"الورديات المعتمدة: {report.get('assigned_count', 0)} — "
                f"المتطابقة: {report.get('matched_count', 0)} — "
                f"الملاحظات: {report.get('mismatch_count', 0)}."
            ),
            (
                f"Assigned shifts: {report.get('assigned_count', 0)} — "
                f"Matched: {report.get('matched_count', 0)} — "
                f"Findings: {report.get('mismatch_count', 0)}."
            ),
            (
                f"已批准班次：{report.get('assigned_count', 0)} — "
                f"匹配：{report.get('matched_count', 0)} — "
                f"异常：{report.get('mismatch_count', 0)}。"
            ),
        ),
    ]
    mismatches = report.get("mismatches") or []
    if not mismatches:
        lines.append(_msg(
            language,
            "لا توجد فروقات ظاهرة في البيانات المتاحة لهذا اليوم.",
            "No visible differences in the available data for this day.",
            "当日可用数据中未见明显差异。",
        ))
        return "\n".join(line for line in lines if line)

    lines.append(_msg(
        language,
        "تفاصيل الملاحظات (للمراجعة فقط):",
        "Findings detail (for review only):",
        "异常明细（仅供审核）：",
    ))
    for index, item in enumerate(mismatches, start=1):
        labels = _TYPE_LABELS.get(item.get("mismatch_type"))
        label = _msg(language, *labels) if labels else item.get("mismatch_type")
        diff = item.get("difference_minutes")
        diff_text = (
            _msg(language, f" — الفرق: {diff} دقيقة", f" — difference: {diff} min", f" — 差值：{diff} 分钟")
            if diff is not None else ""
        )
        lines.append(
            f"{index}) {item.get('employee_code')} — {item.get('employee_name')} — "
            f"{label}{diff_text}."
        )
        if item.get("scheduled_start") and item.get("scheduled_end"):
            lines.append(
                _msg(language, "   الوردية: ", "   Shift: ", "   班次：")
                + f"{item['scheduled_start']} → {item['scheduled_end']}"
            )
        punches = item.get("actual_punches") or []
        if punches:
            lines.append(
                _msg(language, "   البصمات: ", "   Punches: ", "   打卡：") + ", ".join(punches)
            )
        if item.get("detail"):
            lines.append(f"   {item['detail']}")
    lines.append(_msg(
        language,
        "لم يتم اعتماد أي حضور أو تعديل راتب. راجع الملاحظات ثم قرر يدويًا.",
        "No attendance was approved and no payroll changed. Review the findings, then decide manually.",
        "未批准任何考勤，也未修改任何工资。请审核异常后手动决定。",
    ))
    return "\n".join(lines)


def format_security_comparison_report_ar(report: dict[str, Any]) -> str:
    """Backward-compatible Arabic rendering (kept for existing callers/tests)."""
    return format_security_comparison_report(report, language="ar")


def answer_security_roster_comparison(question: str, language: str = "ar") -> str:
    """Entry point for the AI assistant analysis path."""
    try:
        work_date = parse_work_date_from_question(question)
    except ValueError:
        return _msg(
            language,
            "التاريخ غير صحيح. اكتب التاريخ بصيغة YYYY-MM-DD.",
            "The date is not valid. Write it as YYYY-MM-DD.",
            "日期无效，请使用 YYYY-MM-DD 格式。",
        )
    report = load_security_fingerprint_comparison(work_date)
    return format_security_comparison_report(report, language=language)
