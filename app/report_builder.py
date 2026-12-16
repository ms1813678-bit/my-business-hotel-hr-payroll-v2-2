"""Custom HR report builder: selectable content, department-grouped preview, matching exports.

The approved reports redesign lets the HR administrator pick exactly which data appears
in a report. This module resolves a report selection (type, period, scope, fields) into
a department-grouped result with a summary, a comparison against the previous equivalent
period, and data-gap warnings, then renders the same selection as Excel or PDF.
"""
from __future__ import annotations

from app.print_layout import TITLE_SEPARATOR as _TITLE_SEP
from app.print_layout import XLSX_HOTEL_SEPARATOR as _XLSX_HOTEL_SEP

from contextvars import ContextVar

import json
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.print_amounts import fmt_pounds, printed_pounds, printed_total, rounding_gap
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import CAIRO_TZ
from app.open_month import today_cairo
from app.xlsx_safety import neutralize_formula_cells
from app.models import (
    AdvanceRequest,
    AttendanceDailyRecord,
    AttendanceMonth,
    Department,
    Employee,
    LeaveRecord,
    LeaveType,
    PayrollItem,
    PayrollRun,
    ReportPreset,
    StaffAction,
)

REPORT_TYPE_PAYROLL = "payroll"

# Mo's decision, approved on 7 Dec 2026: the payroll report counts draft payslip lists and attendance
# that was never approved, so it says so above the figures. The numbers do not change and nothing is blocked.
PAYROLL_DRAFT_WARNING = {
    "ar": "تنبيه: التقرير يشمل مسودات قسائم رواتب أو حضورًا لم يُعتمد بعد، والأرقام المعروضة محسوبة عليها.",
    "en": "Warning: the report includes draft payslip lists or attendance that has not been approved yet, and the figures shown are calculated on them.",
    "zh": "提示：报告包含工资单草稿或尚未批准的考勤，所示数字按此计算。",
}


def payroll_draft_warning(language: str) -> str:
    """The payroll report's warning sentence in that language. Whether it is shown is payroll_has_drafts' answer."""
    return PAYROLL_DRAFT_WARNING.get(language, PAYROLL_DRAFT_WARNING["ar"])


def payroll_has_drafts(db: Session, start_date: date, end_date: date) -> bool:
    """Whether the report's period really holds a draft payslip list or attendance that was never approved.

    The warning was printed on every payroll report, so a closed approved month told the reader its figures were
    calculated on drafts (measured 11 Dec 2026: an approved October export with no attendance rows at all). The
    decision it carries is Mo's, 7 Dec 2026 11:30: the warning appears **when the report includes** drafts or
    unapproved attendance. The condition is read from the rows, not from a flag on the run.
    """
    # The dates are the resolved ones the report itself covers. A raw selection can carry None for both, and a Date
    # column compared to None raises inside SQLAlchemy instead of answering - which took /reports/view down when it was
    # opened without parameters (11 Dec 2026).
    if start_date is None or end_date is None:
        raise ValueError("payroll_has_drafts needs the resolved period, not an unresolved selection")
    start, end = start_date, end_date
    draft_run = db.scalar(select(PayrollRun.id).where(
        PayrollRun.status.in_(("draft", "reopened")),
        PayrollRun.period_start <= end, PayrollRun.period_end >= start,
    ).limit(1))
    if draft_run is not None:
        return True
    unapproved = db.scalar(select(AttendanceMonth.id).where(
        AttendanceMonth.status != "approved",
        AttendanceMonth.period_start <= end, AttendanceMonth.period_end >= start,
    ).limit(1))
    if unapproved is not None:
        return True
    approved_month = db.scalar(select(AttendanceMonth.id).where(
        AttendanceMonth.status == "approved",
        AttendanceMonth.period_start <= start, AttendanceMonth.period_end >= end,
    ).limit(1))
    if approved_month is not None:
        return False
    # Daily attendance with no approved month behind it is attendance nobody approved.
    return db.scalar(select(AttendanceDailyRecord.id).where(
        AttendanceDailyRecord.work_date >= start, AttendanceDailyRecord.work_date <= end,
    ).limit(1)) is not None
REPORT_TYPE_ATTENDANCE = "attendance"
REPORT_TYPE_ADVANCES = "advances"
REPORT_TYPE_LEAVE = "leave"
REPORT_TYPE_STAFF_ACTIONS = "staff_actions"
REPORT_TYPE_COMPREHENSIVE = "comprehensive"
REPORT_TYPES = [
    REPORT_TYPE_PAYROLL,
    REPORT_TYPE_ATTENDANCE,
    REPORT_TYPE_ADVANCES,
    REPORT_TYPE_LEAVE,
    REPORT_TYPE_STAFF_ACTIONS,
    REPORT_TYPE_COMPREHENSIVE,
]
REPORT_TYPE_LABELS = {
    REPORT_TYPE_PAYROLL: "رواتب",
    REPORT_TYPE_ATTENDANCE: "حضور وانصراف",
    REPORT_TYPE_ADVANCES: "سلف",
    REPORT_TYPE_LEAVE: "إجازات",
    REPORT_TYPE_STAFF_ACTIONS: "جزاءات ومكافآت",
    REPORT_TYPE_COMPREHENSIVE: "شامل",
}

EMPLOYEE_FIELD_DEFS = [
    ("emp_name", "اسم الموظف"),
    ("emp_code", "رقم الموظف"),
    ("emp_department", "القسم"),
    ("emp_nationality", "الجنسية (مصري / أجنبي)"),
    ("emp_id_proof", "إثبات الهوية — الرقم القومي للمصري، الباسبور للأجنبي"),
    ("emp_hire_date", "تاريخ التعيين"),
]
PAYROLL_FIELD_DEFS = [
    # Mo, 6 Dec 2026 22:17 (item 3): this column carries the base after proration, so it says so;
    # the plain "الأساسي" is the contracted basis the workbook's Basic column shows.
    ("pay_basic", "الأساسي بعد التناسب"),
    # The column also carries the leave-balance allowance, which has its own line in the breakdown below it: a row
    # with 450 of leave allowance and 550 of incentives read a column of 1,000 over a breakdown of 550 and 450, and
    # the name was the only thing missing. No figure moved (review, 11 Dec 2026).
    ("pay_allowances", "البدلات والحوافز وبدل الإجازات"),
    ("pay_deductions", "الخصومات والجزاءات"),
    ("pay_advances", "السلف المخصومة"),
    ("pay_net", "صافي الراتب"),
    # The carry and the rounding gap print beside the net on the register; a custom report could show a carried
    # total of 1,000 without saying whose it was (reviewer, 9 Dec 2026).
    ("pay_carried_out", "مرحَّل إلى الشهر التالي"),
    ("pay_gap", "فرق التقريب"),
    ("pay_work_days", "عدد أيام العمل"),
]
ATTENDANCE_FIELD_DEFS = [
    ("att_present", "أيام الحضور"),
    ("att_absent", "أيام الغياب"),
    ("att_late", "التأخير (بالدقائق)"),
    ("att_overtime", "الوقت الإضافي (بالساعات)"),
]
FIELD_LABELS = dict(EMPLOYEE_FIELD_DEFS + PAYROLL_FIELD_DEFS + ATTENDANCE_FIELD_DEFS)
ALL_FIELD_KEYS = set(FIELD_LABELS)
NUMERIC_FIELDS = {
    "pay_basic",
    "pay_allowances",
    "pay_deductions",
    "pay_advances",
    "pay_net",
    "pay_carried_out",
    "pay_gap",
    "pay_work_days",
    "att_present",
    "att_absent",
    "att_late",
    "att_overtime",
}
# Printed money: these columns carry pounds and print as whole numbers, rounded line by line (Mo, 6 Dec 2026 22:17-22:19).
# "amount" is the money column of the advances and staff-action reports. Without it those cells printed piastres
# while their total printed whole pounds, so 333.34 + 333.33 + 333.33 printed 1,000.00 against a total of 999
# (reviewer, 9 Dec 2026). Each line rounds on its own and the total is the sum of the printed lines.
MONEY_FIELDS = {"pay_basic", "pay_allowances", "pay_deductions", "pay_advances", "pay_net", "amount",
                 "pay_carried_out", "pay_gap"}

# The custom report's cell text size. At 7.5pt a date needs 16.66mm, which is wider than the 16.08mm a 16-column A4
# landscape table leaves beside a 33mm name column, so the date breaks mid-value; at 7pt it needs 15.64mm and fits.
# The name floor and this size are one decision (waiting on Mo): changing the size is this line.
CUSTOM_PDF_CELL_FONT = 7.0
CUSTOM_PDF_CELL_LEADING = 7.8
DEFAULT_FIELDS = {
    "emp_name",
    "emp_code",
    "emp_department",
    "emp_nationality",
    "emp_id_proof",
    "pay_basic",
    "pay_allowances",
    "pay_deductions",
    "pay_advances",
    "pay_net",
}
# Field groups offered per report type; the payroll report matches the approved design.
FIELD_GROUPS_BY_TYPE = {
    REPORT_TYPE_PAYROLL: ["employee", "payroll", "attendance"],
    REPORT_TYPE_ATTENDANCE: ["employee", "attendance"],
    REPORT_TYPE_ADVANCES: ["employee"],
    REPORT_TYPE_LEAVE: ["employee"],
    REPORT_TYPE_STAFF_ACTIONS: ["employee"],
    REPORT_TYPE_COMPREHENSIVE: ["employee"],
}
FIELD_GROUP_DEFS = {
    "employee": ("بيانات الموظف", EMPLOYEE_FIELD_DEFS),
    "payroll": ("الرواتب", PAYROLL_FIELD_DEFS),
    "attendance": ("الحضور", ATTENDANCE_FIELD_DEFS),
}

PERIOD_CHOICES = ["this_month", "last_month", "last_3_months", "custom"]
STATUS_CHOICES = ["active", "all", "archived"]

ADVANCE_STATUS_LABELS = {
    "pending": "معلقة",
    "approved": "معتمدة",
    "paid": "مصروفة",
    "rejected": "مرفوضة",
    "deducted": "مخصومة",
}
LEAVE_STATUS_LABELS = {"draft": "مسودة", "confirmed": "مؤكدة", "cancelled": "ملغاة"}
ACTION_STATUS_LABELS = {"draft": "مسودة", "approved": "معتمد", "cancelled": "ملغي"}
ACTION_KIND_LABELS = {"sanction": "جزاء", "reward": "مكافأة"}

_AR_MONTHS = [
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
]


def month_label(value: date) -> str:
    return f"{_AR_MONTHS[value.month - 1]} {value.year}"


def _month_start(value: date) -> date:
    return date(value.year, value.month, 1)


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + (value.month - 1) + months
    return date(month_index // 12, month_index % 12 + 1, 1)


@dataclass
class ReportSelection:
    report_type: str = REPORT_TYPE_PAYROLL
    start_date: date | None = None
    end_date: date | None = None
    period_choice: str = "this_month"
    department_id: int | None = None
    employee_id: int | None = None
    employee_status: str = "active"
    compare_like_for_like: bool = True
    # Monthly-PDF only (writer default / not verified, older note dated 2026-11-23): payroll and attendance
    # sections show approved data only, so summary, details and charts agree.
    # Custom reports keep the default False and are unchanged.
    approved_only: bool = False
    # Monthly-PDF only (writer default / not verified, older note dated 2026-11-23): a leave spanning months
    # shows each month's own calendar days in that month, and charged days
    # count once in the month the leave starts. Custom reports keep the
    # default False and are unchanged.
    monthly_leave_clipping: bool = False
    monthly_leave_status: str | None = None
    monthly_leave_language: str | None = None
    # Monthly-PDF only: a full-calendar-month section compares against the
    # previous calendar month. The equal-length shift used by custom reports
    # would end inside the month before last for 31-day months and catch that
    # run too, since payroll items match runs by overlap. Custom reports keep
    # the default False and are unchanged.
    monthly_calendar_comparison: bool = False
    fields: set[str] = field(default_factory=lambda: set(DEFAULT_FIELDS))

    def to_config(self) -> dict:
        return {
            "report_type": self.report_type,
            "period_choice": self.period_choice,
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "end_date": self.end_date.isoformat() if self.end_date else None,
            "department_id": self.department_id,
            "employee_id": self.employee_id,
            "employee_status": self.employee_status,
            "compare_like_for_like": self.compare_like_for_like,
            "fields": sorted(self.fields),
        }

    @classmethod
    def from_config(cls, config: dict) -> "ReportSelection":
        selection = cls()
        apply_config(selection, config)
        return selection


def _parse_int(value) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _parse_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        return None


def apply_config(selection: ReportSelection, config: dict) -> None:
    """Apply stored or submitted parameters onto a selection, validating every value."""
    report_type = str(config.get("report_type") or "").strip()
    if report_type in REPORT_TYPES:
        selection.report_type = report_type
    period_choice = str(config.get("period_choice") or "").strip()
    if period_choice in PERIOD_CHOICES:
        selection.period_choice = period_choice
    start = _parse_date(config.get("start_date"))
    end = _parse_date(config.get("end_date"))
    if start is not None:
        selection.start_date = start
    if end is not None:
        selection.end_date = end
    if "department_id" in config:
        selection.department_id = _parse_int(config.get("department_id"))
    if "employee_id" in config:
        selection.employee_id = _parse_int(config.get("employee_id"))
    status = str(config.get("employee_status") or "").strip()
    if status in STATUS_CHOICES:
        selection.employee_status = status
    if "compare_like_for_like" in config:
        selection.compare_like_for_like = bool(config.get("compare_like_for_like"))
    fields = config.get("fields")
    if isinstance(fields, (list, tuple, set)) and fields:
        chosen = {str(item) for item in fields} & ALL_FIELD_KEYS
        if chosen:
            selection.fields = chosen


def resolve_period(selection: ReportSelection, today: date | None = None) -> tuple[date, date]:
    today = today or today_cairo()
    # Mo, 6 Dec 2026 (option 3 of three): payroll needs whole months, so the payroll report opens on the last
    # complete month, never on a month-to-date period that would be refused. A custom range is left exactly as
    # entered and refused if it is not whole. Every other report type keeps its month-to-date default.
    if selection.report_type == REPORT_TYPE_PAYROLL:
        if selection.period_choice == "this_month":
            return _add_months(_month_start(today), -1), _month_start(today) - timedelta(days=1)
        if selection.period_choice == "last_3_months":
            return _add_months(_month_start(today), -3), _month_start(today) - timedelta(days=1)
    if selection.period_choice == "last_month":
        first = _add_months(_month_start(today), -1)
        return first, _month_start(today) - timedelta(days=1)
    if selection.period_choice == "last_3_months":
        return _add_months(_month_start(today), -2), today
    if selection.period_choice == "custom":
        start = selection.start_date or _month_start(today)
        end = selection.end_date or today
        if end < start:
            raise ValueError("تاريخ النهاية قبل تاريخ البداية.")
        return start, end
    return _month_start(today), today


def selection_from_params(params) -> ReportSelection:
    """Build a selection from request query parameters."""
    selection = ReportSelection()
    config = {
        "report_type": params.get("report_type"),
        "period_choice": params.get("period"),
        "start_date": params.get("start_date"),
        "end_date": params.get("end_date"),
        "department_id": params.get("department_id"),
        "employee_id": params.get("employee_id"),
        "employee_status": params.get("employee_status"),
    }
    if hasattr(params, "getlist"):
        fields = params.getlist("fields")
    else:
        fields = params.get("fields")
    config["fields"] = fields
    apply_config(selection, config)
    selection.compare_like_for_like = params.get("lfl") in ("1", "on", "true", "yes")
    # Explicit dates without an explicit period choice mean a custom range.
    if not params.get("period") and (params.get("start_date") or params.get("end_date")):
        selection.period_choice = "custom"
    return selection


def preset_config_from_params(params) -> dict:
    selection = selection_from_params(params)
    return selection.to_config()


def _previous_period(start: date, end: date) -> tuple[date, date]:
    """The custom report's original comparison: a plain equal-length shift.

    Owner constraint: the custom report flow is unchanged. The monthly-PDF
    wrapper uses _previous_calendar_month below for its own bounds instead."""
    length = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    return prev_end - timedelta(days=length - 1), prev_end


def _previous_whole_months(start: date, end: date) -> tuple[date, date] | None:
    """The same number of whole calendar months immediately before, or None if the period is not whole months.

    Mo, 6 Dec 2026 22:17 (item 1: "اقترن بالفتره بالظبط بجميع حساباتها"): the comparison is the
    period immediately before, exactly, with its own days. An equal-length shift lands a 31-day month across two
    months (1-31 October shifted back is 31 August - 30 September), and the payroll lookup matches runs by
    overlap, so those two months were added together and the comparison read about double.
    """
    if start.day != 1 or _add_months(start, 1) - timedelta(days=1) != end:
        # Several whole months in a row is still whole months: count them and step back by that many.
        month = start
        count = 0
        while month <= end:
            last = _add_months(month, 1) - timedelta(days=1)
            if month.day != 1 or last > end:
                return None
            count += 1
            month = _add_months(month, 1)
        if count == 0:
            return None
        return _add_months(start, -count), start - timedelta(days=1)
    return _add_months(start, -1), start - timedelta(days=1)


def _comparison_period(start: date, end: date) -> tuple[date, date]:
    """The period a report compares against: the whole calendar months before it when the period is whole
    months, and the original equal-length shift otherwise (Mo, 6 Dec 2026 22:17, item 1)."""
    return _previous_whole_months(start, end) or _previous_period(start, end)


def _previous_calendar_month(start: date, end: date) -> tuple[date, date]:
    """Monthly-PDF comparison only: a full calendar month compares against the
    previous calendar month, since the payroll lookup matches runs by overlap
    and an equal-length shift (ending 31/08 for an October period) would also
    catch the August run. Other ranges keep the equal-length shift."""
    if start.day == 1 and _add_months(start, 1) - timedelta(days=1) == end:
        return _add_months(start, -1), start - timedelta(days=1)
    return _previous_period(start, end)


def _scoped_employees(db: Session, selection: ReportSelection, *, apply_status: bool = True) -> list[Employee]:
    # The department comes with the employees in one query: reading it per row
    # cost one statement per employee in every grouped report (item 2).
    query = select(Employee).options(selectinload(Employee.department)).order_by(Employee.code)
    if apply_status:
        if selection.employee_status == "active":
            query = query.where(Employee.status == "active")
        elif selection.employee_status == "archived":
            query = query.where(Employee.status == "archived")
    if selection.department_id is not None:
        query = query.where(Employee.department_id == selection.department_id)
    if selection.employee_id is not None:
        query = query.where(Employee.id == selection.employee_id)
    return list(db.scalars(query).all())


def _id_proof(employee: Employee) -> str:
    if (employee.nationality or "egyptian") == "foreign":
        return f"باسبور {employee.passport_number}" if employee.passport_number else "—"
    return employee.national_id or "—"


def _nationality_label(employee: Employee) -> str:
    """The recorded nationality, or "غير مسجل". An empty value used to print "مصري", which is a claim the record does
    not make: the migration that added the column filled it in for everyone, and the report repeated it (16 Dec 2026).
    Behaviour that needs an answer (the ID proof) still reads an empty value as Egyptian."""
    if not employee.nationality:
        return "غير مسجل"
    return "أجنبي" if employee.nationality == "foreign" else "مصري"


def _employee_cell(employee: Employee, key: str):
    if key == "emp_name":
        return _bl_person(employee)
    if key == "emp_code":
        return employee.code
    if key == "emp_department":
        return _bl_department(employee.department)
    if key == "emp_nationality":
        return _nationality_label(employee)
    if key == "emp_id_proof":
        return _id_proof(employee)
    if key == "emp_hire_date":
        return employee.hire_date.strftime("%d/%m/%Y") if employee.hire_date else "—"  # item O: dd/mm/yyyy, as the register and payslip print
    return ""


def _payroll_items(db: Session, employee_ids: list[int], start: date, end: date, *, approved_only: bool = False) -> list[PayrollItem]:
    if not employee_ids:
        return []
    query = (
        select(PayrollItem)
        .join(PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id)
        .where(PayrollRun.period_start <= end, PayrollRun.period_end >= start)
        .where(PayrollItem.employee_id.in_(employee_ids))
    )
    if approved_only:
        query = query.where(PayrollRun.status.in_(("approved", "closed")))
    return list(db.scalars(query).all())


def _item_earnings(item: PayrollItem) -> Decimal:
    from app.allowance_catalog import total as allowance_total
    return (
        allowance_total(item) +
        item.base_salary
        + item.attendance_bonus
        + item.performance_bonus
        + item.occupancy_bonus
        + item.overtime_amount
        + item.other_bonus
        + item.staff_reward_amount
        # The cash-out is not salary but it is pay, and it is inside the net (rules item 1, Mo's explicit approval
        # 28 Nov 2026 16:32, wamid ...MEI0NTI0MzcA), so an earnings figure that leaves it out cannot reach the net it
        # is compared with.
        + (item.leave_cash_amount or 0)
    )


def _item_deductions(item: PayrollItem, *, include_advances: bool = True) -> Decimal:
    """The item's deduction total, cancelled lines at zero: the same helper the payslip and the net use."""
    from app.payroll_workflow import deduction_line_amounts
    effective = deduction_line_amounts(item)
    total = (
        effective["absence_deduction"]
        + effective["lateness_deduction"]
        + effective["insurance_share"]
        + effective["taxes"]
        + effective["other_deductions"]
        + effective["staff_sanction_amount"]
        + effective["carried_in_deduction"]
    )
    if include_advances:
        total += effective["advance_deduction"]
    return total


def _payroll_totals(db: Session, employee_ids: list[int], start: date, end: date, *, approved_only: bool = False) -> dict:
    items = _payroll_items(db, employee_ids, start, end, approved_only=approved_only)
    earnings = sum((_item_earnings(item) for item in items), Decimal(0))
    deductions = sum((_item_deductions(item) for item in items), Decimal(0))
    net = sum((item.net_pay for item in items), Decimal(0))
    return {
        "earnings": earnings,
        "deductions": deductions,
        "net": net,
        "carried_out": sum((Decimal(str(item.carried_out_amount or 0)) for item in items), Decimal(0)),
        "employees": len({item.employee_id for item in items}),
    }


def _attendance_stats(db: Session, employee_ids: list[int], start: date, end: date, *, approved_only: bool = False) -> dict[int, dict]:
    stats = {emp_id: {"present": 0, "unreviewed": 0} for emp_id in employee_ids}
    if not employee_ids:
        return stats
    query = (
        select(AttendanceDailyRecord)
        .where(AttendanceDailyRecord.work_date >= start, AttendanceDailyRecord.work_date <= end)
        .where(AttendanceDailyRecord.employee_id.in_(employee_ids))
    )
    if approved_only:
        query = query.where(AttendanceDailyRecord.status == "approved")
    records = db.scalars(query).all()
    for record in records:
        bucket = stats.setdefault(record.employee_id, {"present": 0, "unreviewed": 0})
        if record.status == "approved" and (record.worked_minutes or 0) > 0:
            bucket["present"] += 1
        if record.status in ("needs_review", "ready_for_review"):
            bucket["unreviewed"] += 1
    return stats


def _sum_items(items: list[PayrollItem], attribute: str) -> Decimal:
    return sum((getattr(item, attribute) for item in items), Decimal(0))


def list_sep(language: str) -> str:
    """Language-pure list separator: Arabic comma only in Arabic."""
    return {"en": ", ", "zh": "\u3001"}.get(language, "\u060c ")


_SIGNATURE_LABELS = {"إعداد": {"en": "Prepared by", "zh": "编制"}, "مراجعة": {"en": "Reviewed by", "zh": "审核"}}


def _signature_label(ar_label: str, L, language: str) -> str:
    """Report signature lines are 'Prepared by'/'Reviewed by'; the shared dict keys serve the UI senses ('Set up'/'Review')."""
    if _BL.get():
        return _bl_plain([ar_label if l == "ar" else (_SIGNATURE_LABELS.get(ar_label, {}).get(l) or _L_single(ar_label, l)) for l in _BL.get()])
    return _SIGNATURE_LABELS.get(ar_label, {}).get(language) or L(ar_label)


def _signature_line(label: str, L, language: str) -> str:
    dots = ": .............................."
    if _BL.get():
        return _signature_label(label, L, language) + dots  # one dotted line
    return _signature_label(label, L, language) + dots


def _employee_count_label_single(count, language):
    word = ("Employee" if count == 1 else "Employees") if language == "en" else ("名员工" if language == "zh" else "موظف")
    return f"{count} {word}"


def _employee_count_label(count: int, L, language: str) -> str:
    """Scope-line 'N <employee>' with an English plural; ar/zh words do not inflect."""
    if _BL.get():
        return f"{count} " + _bl_join([_employee_count_label_single(count, l)[len(str(count)) + 1:] for l in _BL.get()])
    word = ("Employee" if count == 1 else "Employees") if language == "en" else ("名员工" if language == "zh" else "موظف")
    return f"{count} {word}"


def _full_width_row(sheet, row, columns: int = 8, height: int | None = None) -> None:
    """One sentence across the sheet, wrapped, with the height its lines need.

    Written into column A alone, a title, period line or note printed only as far as that column's edge: the Arabic
    chart title, the period lines and the notes were cut mid-sentence on the monthly and custom Excel pages
    The wording is never shortened, only the cell is widened.
    """
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter
    from app.print_layout import display_width

    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=columns)
    cell = sheet.cell(row=row, column=1)
    cell.alignment = Alignment(wrap_text=True, vertical="top")
    span = sum((sheet.column_dimensions[get_column_letter(c)].width or 8.43) for c in range(1, columns + 1))
    lines = max(1, -(-int(display_width(str(cell.value or ""))) // max(20, int(span))))
    # A caller's height is a floor, not a ceiling: a longer note added later must grow the row, not clip.
    sheet.row_dimensions[row].height = max(height or 0, max(15, lines * 14))


def _all_rows(result):
    """Every printed row of a result, whatever grouping it carries, for the width rule."""
    rows = []
    for group in getattr(result, "groups", None) or []:
        rows.extend(group.get("rows") or [])
    return rows


def _detail_col_widths(columns, available_width: float, rows=None) -> list[float]:
    """Equal column widths, with a floor for employee-name columns: long
    Arabic+Latin names wrap into stray glyph fragments in very narrow cells.

    A column that prints a dash on every row carries no figure, so the name column takes its width from those first.
    Without that, a 16-column table gives every column 48.6pt, the 33mm floor would need 3pt from each of the other
    fifteen, and the 18mm guard below refuses - so the floor silently never applied and the name column built at
    17.14mm with names split mid-word. Only when no column is blank does the deficit come evenly
    from the others, and even then nothing falls below 18mm."""
    from reportlab.lib.units import mm

    count = max(1, len(columns))
    widths = [available_width / count] * count
    name_indexes = [i for i, col in enumerate(columns) if col[0] == "emp_name" or (_BL.get() and col[0] == "emp_id_proof")]
    # Text columns that print words, not figures, need room for those words: the name at 33mm, the department at
    # 22mm, so a department name stops wrapping to three lines that push past its row band.
    text_floors = {"emp_department": 22 * mm}
    for index, col in enumerate(columns):
        if col[0] in text_floors and index not in name_indexes:
            name_indexes = name_indexes + [index]
    others = [i for i in range(count) if i not in name_indexes]
    minimum = 33 * mm
    blank_floor = 15 * mm  # a dash column still has to hold its header on two lines

    def blank(index):
        if not rows:
            return False
        key = columns[index][0]
        return all(row.get(key) in (None, "", 0, Decimal("0"), Decimal("0.00")) for row in rows)

    for i in name_indexes:
        minimum = text_floors.get(columns[i][0], 33 * mm)
        minimum = text_floors.get(columns[i][0], 33 * mm)
        if widths[i] >= minimum or not others:
            continue
        deficit = minimum - widths[i]
        blanks = [j for j in others if blank(j)]
        if blanks:
            # Take from the dash-only columns down to their own floor, and only spill onto the rest if that is not
            # enough - so the columns that print real figures keep their width.
            spare = sum(max(Decimal("0"), Decimal(str(widths[j] - blank_floor))) for j in blanks)
            if spare >= deficit:
                for j in blanks:
                    share = min(widths[j] - blank_floor, deficit)
                    widths[j] -= share
                    deficit -= share
                    if deficit <= 0:
                        break
                widths[i] = minimum
                continue
        take = deficit / len(others)
        if all(widths[j] - take >= 18 * mm for j in others):
            for j in others:
                widths[j] -= take
            widths[i] = minimum
    return widths


_BL_PDF: ContextVar = ContextVar("report_bilingual_pdf", default=False)
_BL: ContextVar = ContextVar("report_bilingual_pair", default=None)  # ("ar","zh") etc. while a bilingual report is built
_LANG: ContextVar = ContextVar("report_language", default="ar")  # the single render language while a report is built


def bilingual_pair():
    return _BL.get()


def _bl_join(parts):
    """One piece of authored text in both languages: a marked group, split back into two full lines when a cell is drawn."""
    parts = list(parts)
    if len({p for p in parts if p}) <= 1:
        return next((p for p in parts if p), "")
    return "\ue000" + "\ue001".join(parts) + "\ue002"


def _bl_plain(parts):
    """Both languages inline in logical order, joined by ' · ' (used where one dotted line or date follows)."""
    out: list[str] = []
    for part in parts:
        if part and part not in out:
            out.append(part)
    return " / ".join(out)


def _bl_dot(parts):
    """Data that needs both languages inside the same cell (e.g. 'الاستقبال · Reception')."""
    out: list[str] = []
    for part in parts:
        if part and part not in out:
            out.append(part)
    return (" \u2063\u00b7 " if _BL_PDF.get() else " \u00b7 ").join(out)


def _bl_person(employee) -> str:
    """English name only in a bilingual report (falls back to the Arabic name when no Latin name is stored)."""
    pair = _BL.get()
    if pair:
        # Mo, 1 Dec 13:46: in bilingual reports a person's name prints in English only. When HR typed no Latin
        # spelling, the generated one is used, never the Arabic name and never a blank.
        from app.ar_translit import latin_name
        return latin_name(employee) or employee.full_name
    # A single-language report prints the name that language prints everywhere else (item K): the
    # EN and ZH reports were printing the Arabic name while the payslip printed the Latin one. A name HR entered in
    # Arabic only has no stored Latin spelling, so it is spelled here.
    from app.localized_names import employee_name
    return employee_name(employee, _LANG.get())


def _bl_department(department) -> str:
    pair = _BL.get()
    if department is None:
        return "—"
    if pair and any(l != "ar" for l in pair) and getattr(department, "name_en", None):
        return _bl_dot([department.name, department.name_en]) if "ar" in pair else department.name_en
    if not pair:
        from app.localized_names import department_name
        return department_name(department, _LANG.get())
    return department.name


def _L(text, language: str):
    """Translate an authored Arabic string; in a bilingual build both languages are joined with ' · '."""
    pair = _BL.get()
    if pair and isinstance(text, str) and text:
        import re as _re
        if text == "إثبات الهوية — الرقم القومي للمصري، الباسبور للأجنبي":  # too long for a two-language header cell
            short = {"ar": "إثبات الهوية", "en": "ID proof", "zh": "身份证明"}
            return _bl_join([short[lg] for lg in pair])
        amount = _re.fullmatch(r"([\d,.\-]+) (ج\.م)", text)
        if amount:  # the number stays once; only the currency word is bilingual
            return amount.group(1) + " " + _bl_join([_L_single(amount.group(2), lg) for lg in pair])
        return _bl_join([_L_single(text, lg) for lg in pair])
    return _L_single(text, language)


def _L_single(text, language: str):
    """Translate an authored Arabic string for exports; data passes through unchanged."""
    if not isinstance(text, str) or not text or language == "ar":
        return text
    from app.i18n import EN, ZH
    table = EN if language == "en" else ZH
    if text in table:
        return table[text]
    for source in sorted(table, key=len, reverse=True):
        if source.endswith(":") and text.startswith(source + " "):
            return table[source] + text[len(source):]
    if text.startswith("باسبور ") and "باسبور" in table:
        # _id_proof() cell for foreign staff: authored prefix + passport number (data).
        return table["باسبور"] + text[len("باسبور"):]
    if " — " in text:
        return " — ".join(_L(part, language) for part in text.split(" — "))
    out = text
    for month_ar in _AR_MONTHS:
        translated = table.get(month_ar)
        if translated and month_ar in out:
            out = out.replace(month_ar, translated)
    if out.endswith(" ج.م") and "ج.م" in table:
        out = out[:-4] + " " + table["ج.م"]
    return out


def _warning_text_ar(warning, language: str = "ar") -> str:
    if isinstance(warning, str):
        return _L(warning, language)
    if warning.get("kind") == "no_payroll":
        label = _L("موظف بدون راتب مسجل في الفترة:", language)
        if language == "en" and warning["count"] == 1 and label.startswith("employees"):
            # English inflects; Arabic and Chinese forms already fit count 1.
            label = "employee" + label[len("employees"):]
        return f"{warning['count']} {label} {str(warning['details']).replace(chr(0x60c) + ' ', list_sep(language))}"
    if warning.get("kind") == "unreviewed_days":
        return f"{warning['count']} {_L('يوم حضور غير محسوم في الفترة لا يدخل في أيام العمل.', language)}"
    if warning.get("kind") == "pending_advances":
        return f"{warning['count']} {_L('طلب سلفة معلق بانتظار الاعتماد في الفترة.', language)}"
    if warning.get("kind") == "draft_leave":
        return f"{warning['count']} {_L('إجازة مسودة غير مؤكدة في الفترة.', language)}"
    if warning.get("kind") == "draft_actions":
        return f"{warning['count']} {_L('إجراء مسودة غير معتمد في الفترة لا يدخل في المبالغ المعتمدة.', language)}"
    return f"{warning['count']} {_L('يوم حضور بانتظار المراجعة؛ أيام الغياب والتأخير تُحسب من مسيرات الرواتب المعتمدة فقط.', language)}"


@dataclass
class ReportResult:
    report_type: str
    title: str
    period_label: str
    start_date: date
    end_date: date
    scope_label: str
    status_label: str
    employee_count: int
    columns: list[tuple[str, str, bool]]
    groups: list[dict]
    totals: dict
    summary: list[tuple[str, object]]
    comparison: dict | None
    warnings: list[dict]
    generated_at: datetime | None = None
    empty: bool = False
    # What the total row calls itself. None keeps the plain «الإجمالي»; a report whose total row adds up rows the
    # reader may not want counted (drafts, for instance) names that in the label instead of leaving two figures on the
    # page that look like they should agree (reviewer, 9 Dec 2026).
    totals_label: str | None = None


# Per-employee amount explanation: every component that builds the net pay,
# in display order, as (key, Arabic label, is_deduction).
# The salary basis is deliberately not listed: it is the figure the other lines are
# computed from, not a summand, and adding it double-counted the base.
PAYROLL_BREAKDOWN_DEFS = [
    ("base_salary", "الأساسي بعد التناسب", False),
    ("catalog_allowances", "بدلات الكتالوج", False),
    ("attendance_bonus", "بدل حضور", False),
    ("performance_bonus", "بدل أداء", False),
    ("occupancy_bonus", "بدل إشغال", False),
    ("overtime_amount", "الوقت الإضافي", False),
    ("other_bonus", "مكافآت أخرى", False),
    ("staff_reward_amount", "مكافأة مالية", False),
    # The cash-out is inside the earnings and the net (rules item 1, 26 Nov 2026), so the breakdown has to show it:
    # without the line, the components printed on the report added up to less than the net printed beside them.
    ("leave_cash_amount", "بدل رصيد الإجازات", False),
    ("carried_in_deduction", "خصم مرحّل من الشهر السابق", True),
    ("absence_deduction", "خصم غياب", True),
    ("lateness_deduction", "خصم تأخير", True),
    ("insurance_share", "تأمينات", True),
    ("taxes", "ضرائب", True),
    ("other_deductions", "خصومات أخرى", True),
    ("advance_deduction", "خصم السلفة", True),
    ("staff_sanction_amount", "جزاء مالي", True),
    # Whole-pound printing can leave the printed lines a pound or two off the printed net, and the payslip and the register
    # say so on a line of its own. This is the same line, signed: positive adds to the lines, negative takes away.
    ("rounding_gap", "فرق التقريب", False),
    ("net_pay", "صافي الراتب", False),
]


class ReportBreakdownDoesNotAddUp(RuntimeError):
    """One employee's printed breakdown is more than whole-pound rounding away from the printed net.

    A deduction that never reached the net, or a net that disagrees with its own lines, would otherwise print under the
    name «فرق التقريب» and read as rounding. The payslip and the register already refuse that (app/payslip.py,
    app/payroll_register.py); the report refuses the same way instead of printing a document nobody can read across.

    The figures travel with the exception (`employee`, `gap`, `limit`) so the screens can name the payslip and the
    difference in the page's language; the message stays the developer's, for the log.
    """

    def __init__(self, message: str, *, employee: str | None = None, gap=None, limit=None):
        super().__init__(message)
        self.employee = employee
        self.gap = gap
        self.limit = limit


def _line_amount(item, key: str, is_deduction: bool) -> Decimal:
    """One breakdown line for one run, exactly as stored: the payslip's own line, not a recomputation."""
    from app.allowance_catalog import total as allowance_total
    from app.payroll_workflow import deduction_line_amount

    if key == "catalog_allowances":
        return allowance_total(item)
    if is_deduction:
        return deduction_line_amount(item, key)
    return Decimal(getattr(item, key) or 0)


def _breakdown_amounts(items: list[PayrollItem]) -> dict:
    """{key: exact amount} summed over the period's runs, every definition but the gap row itself."""
    return {key: sum((_line_amount(item, key, is_deduction) for item in items), Decimal(0))
            for key, _label, is_deduction in PAYROLL_BREAKDOWN_DEFS if key != "rounding_gap"}


def _lines_carrying_an_amount(amounts: dict) -> int:
    """How many printed lines carry money: a zero line adds no rounding error, and the net is not a summand."""
    return sum(1 for key, _label, _is_deduction in PAYROLL_BREAKDOWN_DEFS
               if key not in ("rounding_gap", "net_pay") and amounts[key] != 0)


def breakdown_rounding(amounts: dict, lines_carrying_an_amount: int, carried) -> tuple[Decimal, Decimal]:
    """(gap, limit): the pounds whole-pound printing moves on one employee's breakdown, and the most rounding explains.

    The gap is the register's own equation (`app.print_amounts.rounding_gap`), so the report's line and the register's
    column are the same arithmetic and not two that happen to agree: earnings - deductions + carried + gap = printed net.

    The limit is the payslip's: each line that prints with an amount can be off by half a pound, so it is half the number
    of lines carrying an amount. The report adds the runs up exactly and rounds the totals once, so two runs whose lines
    each round up can cancel in the total and the count is the total's own lines, not one count per run.
    """
    # The printed totals are the sums of the printed lines, not the exact sums rounded once: that is what the reader
    # adds up on the page, and it is what the register passes too (app/payroll_register.py, _printed_earn).
    earnings = printed_total(amounts[key] for key, _label, is_deduction in PAYROLL_BREAKDOWN_DEFS
                             if not is_deduction and key not in ("rounding_gap", "net_pay"))
    deductions = printed_total(amounts[key] for key, _label, is_deduction in PAYROLL_BREAKDOWN_DEFS if is_deduction)
    gap = rounding_gap(amounts["net_pay"], earnings, deductions, carried)
    return gap, Decimal(lines_carrying_an_amount) / 2


def _payroll_breakdown(items: list[PayrollItem]) -> list[tuple[str, Decimal, bool]]:
    """Sum every pay component across the period's runs for one employee, as it prints: whole pounds, line by line.

    The screen's breakdown printed the piastres ("1,312.50") beside a printed total of 3,813, while the PDF and the
    workbook rounded each line, so one report came out in two shapes and one of them broke the owner's rule that printed
    amounts carry no piastres (6 Dec 2026; reviewer on 615f2ab8). The rounding now happens here, once, and every output
    reads it; the difference it leaves is its own signed «فرق التقريب» line, the way the payslip and the register print it.
    """
    amounts = _breakdown_amounts(items)
    carried = _sum_items(items, "carried_out_amount")
    gap, limit = breakdown_rounding(amounts, _lines_carrying_an_amount(amounts), carried)
    if abs(gap) > limit:
        raise ReportBreakdownDoesNotAddUp(
            f"breakdown is {gap} off the printed net for {getattr(items[0], 'employee_code_snapshot', '') or '?'}; "
            f"whole-pound rounding explains at most {limit}",
            employee=getattr(items[0], "employee_code_snapshot", None) or "?",
            gap=gap, limit=limit)
    return [(label, gap if key == "rounding_gap" else printed_pounds(amounts[key]), is_deduction)
            for key, label, is_deduction in PAYROLL_BREAKDOWN_DEFS]


def _ordered_columns(selection: ReportSelection, group_keys: list[str]) -> list[tuple[str, str, bool]]:
    columns = []
    for group_key in group_keys:
        for key, label in FIELD_GROUP_DEFS[group_key][1]:
            if key in selection.fields:
                columns.append((key, label, key in NUMERIC_FIELDS))
    return columns


def _period_departments(db: Session, items_by_employee: dict[int, list[PayrollItem]]) -> dict[int, str]:
    """Writer default (Mo may change): payroll and attendance reports show the department name saved on
    the employee's latest payroll item in the period, so an old month keeps the department it had then.
    Employees with no payroll item in the period are not listed here and fall back to the current department."""
    names: dict[int, str] = {}
    run_ids = {item.payroll_run_id for items in items_by_employee.values() for item in items}
    if not run_ids:
        return names
    # One query for every run's period_end: looking the run up per item made the
    # report cost one statement per payroll item (item 2, reports N+1).
    period_ends = dict(
        db.execute(select(PayrollRun.id, PayrollRun.period_end).where(PayrollRun.id.in_(run_ids))).all()
    )
    for employee_id, items in items_by_employee.items():
        latest = max(items, key=lambda item: (period_ends.get(item.payroll_run_id, date.min), item.id))
        if latest.department_name_snapshot:
            if _BL.get():
                names[employee_id] = latest.department_name_snapshot
            else:
                # The group header and the Department column beside it must read the same (item M):
                # the column is translated, the header stayed the stored Arabic snapshot.
                from app.localized_names import item_department
                names[employee_id] = item_department(latest, _LANG.get())
    return names


def _group_rows(rows: list[dict], employees: dict[int, Employee], department_names: dict[int, str] | None = None) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    order: list[str] = []
    for row in rows:
        employee = employees[row["employee_id"]]
        department = (department_names or {}).get(row["employee_id"]) or (_bl_department(employee.department) if employee.department else "بدون قسم")
        if department not in grouped:
            grouped[department] = []
            order.append(department)
        grouped[department].append(row)
    return [{"department": name, "rows": grouped[name]} for name in sorted(order)]


def _fmt_number(value) -> str:
    """Money, and only money: whole amounts with thousands separators. The report page's `fmtnum` filter and the
    PDF's comparison columns both point here, so this stays the amount formatter (reviewer, 9 Dec 2026)."""
    if value is None:
        return "—"
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        # round(float, 2) is half to even: 12.125 printed 12.12 while the ledger stores 12.13. Same money() as every
        # screen and the payslip (the same rule, a latent difference rather than a current one).
        from app.payroll_math import money as _money
        amount = _money(Decimal(str(value)))
        if amount == amount.to_integral_value():
            return f"{int(amount):,}"
        return f"{amount:,.2f}"
    return str(value)


def _fmt_count(value) -> str:
    """A count, a number of days, a headcount: plain, no thousands separator (reviewer, 9 Dec 2026, REP-2). The
    separator made a count read as an amount: an attendance page printed "Worked minutes 1,235" beside Basic 6,000."""
    if value is None:
        return "—"
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        rounded = round(value, 2)
        if rounded == int(rounded):
            return str(int(rounded))
        return f"{rounded:.2f}"
    return str(value)


def _money_cell(value):
    """A money cell holds the figure it prints: the printed whole pound, so the column sums to the total it shows.

    The cells carried the exact piastre figures under a #,##0 display, so a workbook whose rows were 333.34, 333.33
    and 333.33 showed 333 three times and a total of 999, while Excel's own SUM of the cells returned 1,000
    (reviewer, 9 Dec 2026, REP-1).
    """
    return float(printed_pounds(value))


def _pct_change(current: Decimal, previous: Decimal) -> str | None:
    if previous == 0:
        return None
    change = (current - previous) / previous * 100
    return f"{float(change):+.1f}%"


def _gap_pct_change(current: Decimal, previous: Decimal) -> str | None:
    """The change column for a rounding gap, or None when it says nothing.

    A gap is a pound or two of rounding either side of zero, so a percentage of it is noise: one pound of gap after one
    pound of the other sign printed -200.0%. The gap's own two columns already say what moved (Main, 11 Dec 2026).
    """
    if (current < 0) != (previous < 0):
        return None
    return _pct_change(current, previous)


def _build_payroll_result(db: Session, selection: ReportSelection, start: date, end: date) -> ReportResult:
    employees = _scoped_employees(db, selection)
    employee_map = {employee.id: employee for employee in employees}
    items = _payroll_items(db, list(employee_map), start, end, approved_only=selection.approved_only)
    items_by_employee: dict[int, list[PayrollItem]] = {}
    for item in items:
        items_by_employee.setdefault(item.employee_id, []).append(item)

    period_departments = _period_departments(db, items_by_employee)
    attendance = _attendance_stats(db, list(employee_map), start, end, approved_only=selection.approved_only)
    columns = _ordered_columns(selection, ["employee", "payroll", "attendance"])
    rows = []
    leave_cash_total = Decimal(0)
    for employee_id, employee_items in sorted(items_by_employee.items(), key=lambda pair: employee_map[pair[0]].code):
        employee = employee_map[employee_id]
        row = {"employee_id": employee_id}
        for key, _, _ in columns:
            if key.startswith("emp_"):
                row[key] = _employee_cell(employee, key)
                if key == "emp_department" and employee_id in period_departments:
                    row[key] = period_departments[employee_id]
        row["pay_basic"] = _sum_items(employee_items, "base_salary")
        from app.allowance_catalog import total as allowance_total

        row["pay_allowances"] = sum(
            (
                item.attendance_bonus + item.performance_bonus + item.occupancy_bonus
                + item.overtime_amount + item.other_bonus + item.staff_reward_amount
                # The cash-out is inside the net (rules item 1, 28 Nov 2026), so it is inside the earnings this total
                # adds up to as well; it keeps its own line in the summary below.
                + (item.leave_cash_amount or 0)
                + allowance_total(item)
                for item in employee_items
            ),
            Decimal(0),
        )
        row["pay_deductions"] = sum((_item_deductions(item, include_advances=False) for item in employee_items), Decimal(0))
        row["pay_advances"] = _sum_items(employee_items, "advance_deduction")
        row["pay_net"] = _sum_items(employee_items, "net_pay")
        row["pay_leave_cash"] = _sum_items(employee_items, "leave_cash_amount")
        leave_cash_total += row["pay_leave_cash"]
        row["pay_work_days"] = attendance[employee_id]["present"]
        row["att_present"] = attendance[employee_id]["present"]
        row["att_absent"] = _sum_items(employee_items, "absence_days")
        row["att_late"] = _sum_items(employee_items, "late_minutes")
        row["att_overtime"] = _sum_items(employee_items, "overtime_hours")
        row["breakdown"] = _payroll_breakdown(employee_items)
        for key in MONEY_FIELDS & set(row):
            row[key] = printed_pounds(row[key])
        # The report prints the stored net, and the carry gets its own column beside it. The row used to be rewritten
        # as printed earnings minus printed deductions, which is a different number: 6,000.40 plus 100.30 stored
        # 6,101 and printed 6,100, and a row carried at 1,000 against 1,001 printed a net of -1 where the payslip and
        # the register print 0 with the carry beside it. The summary then totalled those residuals and the previous
        # month was compared from the stored figure, so one page held two different nets (reviewer, 9 Dec 2026).
        # Decision 2 of 8 Dec 2026 (R-O3): printed = stored = paid. The carry column is the stored carried amount.
        row["pay_carried_out"] = printed_pounds(_sum_items(employee_items, "carried_out_amount"))
        # The row has to read across: printed earnings - printed deductions - carried + gap = printed net. The gap
        # may only be whole-pound rounding; a larger difference between the stored net and the row's own lines is a
        # disagreement the register refuses to print and the payslip refuses to absorb, so it stays visible here
        # instead of being folded into a column named rounding (reviewer, 9 Dec 2026).
        row["pay_gap"] = rounding_gap(row["pay_net"], row["pay_basic"] + row["pay_allowances"],
                                      row["pay_deductions"] + row["pay_advances"], row["pay_carried_out"])
        rows.append(row)

    # The gap sits inside its own group, on the earning side when the printed lines are short of the net and on the
    # deduction side when they are over it, the same way the register prints it. The carry sits beside the net.
    if any(row["pay_gap"] for row in rows) and not any(column[0] == "pay_gap" for column in columns):
        at = next((index for index, column in enumerate(columns) if column[0] == "pay_net"), len(columns))
        columns.insert(at, ("pay_gap", FIELD_LABELS["pay_gap"], True))
    if any(row["pay_carried_out"] for row in rows) and not any(column[0] == "pay_carried_out" for column in columns):
        at = next((index for index, column in enumerate(columns) if column[0] == "pay_net"), len(columns))
        columns.insert(at + 1, ("pay_carried_out", FIELD_LABELS["pay_carried_out"], True))

    totals = {}
    for key, _, numeric in columns:
        if numeric:
            # A money total is the sum of the printed cells, never the exact sum rounded once, so a total cell can
            # never disagree with the cells above it (the same class as the register's panel).
            values = [row[key] for row in rows] if rows else []
            totals[key] = (printed_total([v for v in values if v is not None])
                           if key in MONEY_FIELDS else sum(values, Decimal(0)))

    totals_all = _payroll_totals(db, list(employee_map), start, end, approved_only=selection.approved_only)
    # Every summary figure is the sum of the printed row figures, so the three lines tie out on paper:
    # earnings - deductions (advances included) = net, and a carried excess is the one line outside the net.
    printed_earnings = sum((row["pay_basic"] + row["pay_allowances"] for row in rows), Decimal(0))
    printed_advances = sum((row["pay_advances"] for row in rows), Decimal(0))
    printed_deductions = sum((row["pay_deductions"] + row["pay_advances"] for row in rows), Decimal(0))
    printed_net = sum((row["pay_net"] for row in rows), Decimal(0))
    printed_carried = sum((row["pay_carried_out"] for row in rows), Decimal(0))
    summary = [
        ("إجمالي المستحقات", f"{fmt_pounds(printed_earnings)} ج.م"),
        # Mo, 6 Dec 2026 22:19 (item 6): one basis everywhere on the page - advances are inside
        # this total, and the advances line right under it shows how much of it they are.
        ("إجمالي الخصومات", f"{fmt_pounds(printed_deductions)} ج.م"),
        (FIELD_LABELS["pay_advances"], f"{fmt_pounds(printed_advances)} ج.م"),
        ("صافي الرواتب", f"{fmt_pounds(printed_net)} ج.م"),
        ("عدد الموظفين", totals_all["employees"]),
    ]
    # Its own line, as the payslip and the register print it, and it is inside the net the report shows above
    # (rules item 1, 28 Nov 2026).
    if leave_cash_total:
        summary.append(("بدل رصيد الإجازات", f"{fmt_pounds(leave_cash_total)} ج.م"))
    # Decision 10: the excess a month could not deduct is shown as its own line, outside the net.
    if printed_carried:
        summary.append(("مرحَّل إلى الشهر التالي", f"{fmt_pounds(printed_carried)} ج.م"))
    printed_gap = sum((row["pay_gap"] for row in rows), Decimal(0))
    if printed_gap:
        summary.append(("فرق التقريب", f"{fmt_pounds(printed_gap)} ج.م"))

    if selection.monthly_calendar_comparison:
        prev_start, prev_end = _previous_calendar_month(start, end)
    else:
        prev_start, prev_end = _comparison_period(start, end)
    # The previous period must reflect who was actually paid then, not today's status:
    # include every employee in scope with payroll evidence in that period.
    history_employees = _scoped_employees(db, selection, apply_status=False)
    history_map = {employee.id: employee for employee in history_employees}
    previous = _payroll_totals(db, list(history_map), prev_start, prev_end, approved_only=selection.approved_only)
    comparison = None
    if previous["employees"] > 0:
        # Membership in each period comes from payroll evidence, not current status.
        prev_items = _payroll_items(db, list(history_map), prev_start, prev_end, approved_only=selection.approved_only)
        current_ids = set(items_by_employee)
        previous_ids = {item.employee_id for item in prev_items}
        continuing = current_ids & previous_ids
        joiners = current_ids - previous_ids
        leavers = previous_ids - current_ids
        continuing_items_current = [item for item in items if item.employee_id in continuing]
        continuing_items_previous = [item for item in prev_items if item.employee_id in continuing]
        # The same printed pounds the summary shows, so the comparison block cannot disagree with it.
        cont_cur_net = printed_total([item.net_pay for item in continuing_items_current])
        cont_prev_net = printed_total([item.net_pay for item in continuing_items_previous])
        joiner_net = printed_total([item.net_pay for item in items if item.employee_id in joiners])
        leaver_prev_net = printed_total([item.net_pay for item in prev_items if item.employee_id in leavers])
        # A "leaver" who is still active may simply lack a payroll run yet.
        still_active_leavers = sum(1 for emp_id in leavers if history_map[emp_id].status == "active")
        # The current column is the same printed figures the summary shows, so the two blocks on one page
        # cannot disagree (Mo, 6 Dec 2026 22:19: "القيمه تخرج صحيحه 100%").
        comparison = {
            "period_label": f"{prev_start.strftime('%d/%m/%Y')} – {prev_end.strftime('%d/%m/%Y')}",
            "items": [
                # The fifth field says whether the row is money: a count printed with separators read as an amount
                # beside the same figure printed plain in the PDF (reviewer, 9 Dec 2026, REP-2).
                # Both sides are printed figures: the current column is the sum of the printed lines, so the previous
                # column has to be the same shape or one row shows two kinds of number.
                ("المستحقات", printed_earnings, printed_pounds(previous["earnings"]), _pct_change(printed_earnings, previous["earnings"]), True),
                ("الخصومات", printed_deductions, printed_pounds(previous["deductions"]), _pct_change(printed_deductions, previous["deductions"]), True),
                ("الصافي", printed_net, printed_pounds(previous["net"]), _pct_change(printed_net, previous["net"]), True),
                ("الموظفون", totals_all["employees"], previous["employees"], _pct_change(Decimal(totals_all["employees"]), Decimal(previous["employees"])), False),
            ],
            "like_for_like": {
                "enabled": selection.compare_like_for_like,
                "continuing_count": len(continuing),
                "continuing_current_net": printed_pounds(cont_cur_net),
                "continuing_previous_net": printed_pounds(cont_prev_net),
                "continuing_pct": _pct_change(cont_cur_net, cont_prev_net),
                "joiners_count": len(joiners),
                "joiners_net": printed_pounds(joiner_net),
                "leavers_count": len(leavers),
                "leavers_previous_net": printed_pounds(leaver_prev_net),
                "still_active_leavers": still_active_leavers,
            },
        }

    warnings = []
    without_payroll = [employee.code for employee in employees if employee.id not in items_by_employee]
    if without_payroll and selection.employee_id is None:
        warnings.append({"kind": "no_payroll", "count": len(without_payroll), "details": "، ".join(without_payroll[:8])})
    unreviewed = sum(bucket["unreviewed"] for bucket in attendance.values())
    if unreviewed:
        warnings.append({"kind": "unreviewed_days", "count": unreviewed, "details": ""})

    return ReportResult(
        report_type=selection.report_type,
        title="تقرير الرواتب",
        period_label=month_label(start) if start.month == end.month and start.year == end.year else f"{start.strftime('%d/%m/%Y')} – {end.strftime('%d/%m/%Y')}",
        start_date=start,
        end_date=end,
        scope_label="",
        status_label="",
        employee_count=totals_all["employees"],
        columns=columns,
        groups=_group_rows(rows, employee_map, period_departments),
        totals=totals,
        summary=summary,
        comparison=comparison,
        warnings=warnings,
        generated_at=datetime.now(CAIRO_TZ),
        empty=not rows,
    )


def _build_attendance_result(db: Session, selection: ReportSelection, start: date, end: date) -> ReportResult:
    employees = _scoped_employees(db, selection)
    employee_map = {employee.id: employee for employee in employees}
    attendance = _attendance_stats(db, list(employee_map), start, end, approved_only=selection.approved_only)
    items = _payroll_items(db, list(employee_map), start, end, approved_only=selection.approved_only)
    items_by_employee: dict[int, list[PayrollItem]] = {}
    for item in items:
        items_by_employee.setdefault(item.employee_id, []).append(item)

    period_departments = _period_departments(db, items_by_employee)
    columns = _ordered_columns(selection, ["employee", "attendance"])
    rows = []
    for employee in employees:
        stats = attendance[employee.id]
        employee_items = items_by_employee.get(employee.id, [])
        if not stats["present"] and not stats["unreviewed"] and not employee_items:
            continue
        row = {"employee_id": employee.id}
        for key, _, _ in columns:
            if key.startswith("emp_"):
                row[key] = _employee_cell(employee, key)
                if key == "emp_department" and employee.id in period_departments:
                    row[key] = period_departments[employee.id]
        row["att_present"] = stats["present"]
        row["att_absent"] = _sum_items(employee_items, "absence_days") if employee_items else None
        row["att_late"] = _sum_items(employee_items, "late_minutes") if employee_items else None
        row["att_overtime"] = _sum_items(employee_items, "overtime_hours") if employee_items else None
        rows.append(row)

    totals = {}
    for key, _, numeric in columns:
        if numeric:
            values = [row[key] for row in rows if row[key] is not None]
            totals[key] = (printed_total(values) if key in MONEY_FIELDS else sum(values, Decimal(0)))

    summary = [
        ("أيام الحضور المعتمدة", sum(bucket["present"] for bucket in attendance.values())),
        ("أيام غير محسومة", sum(bucket["unreviewed"] for bucket in attendance.values())),
        ("عدد الموظفين", len(rows)),
    ]

    if selection.monthly_calendar_comparison:
        prev_start, prev_end = _previous_calendar_month(start, end)
    else:
        prev_start, prev_end = _comparison_period(start, end)
    prev_attendance = _attendance_stats(db, list(employee_map), prev_start, prev_end, approved_only=selection.approved_only)
    prev_present = sum(bucket["present"] for bucket in prev_attendance.values())
    cur_present = sum(bucket["present"] for bucket in attendance.values())
    comparison = None
    if prev_present:
        comparison = {
            "period_label": f"{prev_start.strftime('%d/%m/%Y')} – {prev_end.strftime('%d/%m/%Y')}",
            "items": [
                ("أيام الحضور", Decimal(cur_present), Decimal(prev_present), _pct_change(Decimal(cur_present), Decimal(prev_present)), False),
            ],
        }

    warnings = []
    unreviewed = sum(bucket["unreviewed"] for bucket in attendance.values())
    if unreviewed:
        warnings.append({"kind": "unreviewed_attendance", "count": unreviewed, "details": ""})

    return ReportResult(
        report_type=selection.report_type,
        title="تقرير الحضور والانصراف",
        period_label=month_label(start) if start.month == end.month and start.year == end.year else f"{start.strftime('%d/%m/%Y')} – {end.strftime('%d/%m/%Y')}",
        start_date=start,
        end_date=end,
        scope_label="",
        status_label="",
        employee_count=len(rows),
        columns=columns,
        groups=_group_rows(rows, employee_map, period_departments),
        totals=totals,
        summary=summary,
        comparison=comparison,
        warnings=warnings,
        generated_at=datetime.now(CAIRO_TZ),
        empty=not rows,
    )


def _record_rows(employees: dict[int, Employee], records, employee_columns, record_columns) -> list[dict]:
    rows = []
    for record in records:
        employee = employees.get(record.employee_id)
        if employee is None:
            continue
        row = {"employee_id": record.employee_id}
        for key in employee_columns:
            row[key] = _employee_cell(employee, key)
        for key, getter in record_columns:
            row[key] = getter(record)
        rows.append(row)
    return rows


def _build_advances_result(db: Session, selection: ReportSelection, start: date, end: date) -> ReportResult:
    employees = _scoped_employees(db, selection)
    employee_map = {employee.id: employee for employee in employees}
    records = list(
        db.scalars(
            select(AdvanceRequest)
            .where(AdvanceRequest.request_date >= start, AdvanceRequest.request_date <= end)
            .where(AdvanceRequest.employee_id.in_(list(employee_map) or [0]))
            .order_by(AdvanceRequest.request_date, AdvanceRequest.id)
        ).all()
    )
    employee_columns = [key for key, _, _ in _ordered_columns(selection, ["employee"])]
    record_columns = [
        ("request_date", lambda r: r.request_date.strftime("%d/%m/%Y")),
        ("amount", lambda r: r.amount),
        ("advance_type", lambda r: "مقسطة" if r.advance_type == "installment" else "شهرية"),
        ("status", lambda r: ADVANCE_STATUS_LABELS.get(r.status, r.status)),
        ("payroll_month", lambda r: r.payroll_month.strftime("%m/%Y") if r.payroll_month else "—"),
    ]
    columns = [(k, FIELD_LABELS[k], False) for k in employee_columns] + [
        ("request_date", "تاريخ الطلب", False),
        ("amount", "المبلغ", True),
        ("advance_type", "النوع", False),
        ("status", "الحالة", False),
        ("payroll_month", "شهر الخصم", False),
    ]
    rows = _record_rows(employee_map, records, employee_columns, record_columns)
    # Printed money: the total is the sum of the printed lines, the same figure the summary prints, so the sheet can
    # never show two totals for the same rows (9 Dec 2026: the total was the unrounded sum while the summary rounded).
    total_amount = printed_total([row["amount"] for row in rows])
    summary = [
        ("عدد الطلبات", len(rows)),
        ("إجمالي المبالغ", f"{fmt_pounds(total_amount)} ج.م"),
        ("مصروفة أو مخصومة", sum(1 for r in records if r.status in ("paid", "deducted"))),
    ]
    pending = sum(1 for r in records if r.status == "pending")
    warnings = [{"kind": "pending_advances", "count": pending, "details": ""}] if pending else []
    return ReportResult(
        report_type=selection.report_type,
        title="تقرير السلف",
        period_label=month_label(start) if start.month == end.month and start.year == end.year else f"{start.strftime('%d/%m/%Y')} – {end.strftime('%d/%m/%Y')}",
        start_date=start,
        end_date=end,
        scope_label="", status_label="", employee_count=len({r.employee_id for r in records}),
        columns=columns,
        groups=_group_rows(rows, employee_map),
        totals={"amount": total_amount},
        summary=summary,
        comparison=None,
        warnings=warnings,
        generated_at=datetime.now(CAIRO_TZ),
        empty=not rows,
    )


def _build_leave_result(db: Session, selection: ReportSelection, start: date, end: date) -> ReportResult:
    employees = _scoped_employees(db, selection)
    employee_map = {employee.id: employee for employee in employees}
    records = list(
        db.scalars(
            select(LeaveRecord)
            .where(LeaveRecord.start_date <= end, LeaveRecord.end_date >= start)
            .where(LeaveRecord.employee_id.in_(list(employee_map) or [0]))
            .order_by(LeaveRecord.start_date, LeaveRecord.id)
        ).all()
    )
    if selection.monthly_leave_status is not None:
        if selection.monthly_leave_status not in LEAVE_STATUS_LABELS:
            raise ValueError("Exact monthly leave status required")
        records = [r for r in records if r.status == selection.monthly_leave_status]
    leave_types = {item.id: _leave_type_label(item, selection.monthly_leave_language)
                   if selection.monthly_leave_language in ("ar", "en", "zh") else item.name_ar
                   for item in db.scalars(select(LeaveType)).all()}
    employee_columns = [key for key, _, _ in _ordered_columns(selection, ["employee"])]
    if selection.monthly_leave_clipping:
        # Original start/end stay as context; the day columns reflect this
        # month only so per-employee detail matches the aggregate totals.
        clipped_days = {
            r.id: (min(r.end_date, end) - max(r.start_date, start)).days + 1
            for r in records
        }
        charged_here = {
            r.id: (r.charged_days if r.start_date >= start else 0)
            for r in records
        }
    else:
        clipped_days = {r.id: r.calendar_days for r in records}
        charged_here = {r.id: r.charged_days for r in records}
    record_columns = [
        ("leave_type", lambda r: leave_types.get(r.leave_type_id, "—")),
        ("leave_start", lambda r: r.start_date.strftime("%d/%m/%Y")),
        ("leave_end", lambda r: r.end_date.strftime("%d/%m/%Y")),
        ("calendar_days", lambda r: clipped_days[r.id]),
        ("charged_days", lambda r: charged_here[r.id]),
        ("status", lambda r: LEAVE_STATUS_LABELS.get(r.status, r.status)),
    ]
    columns = [(k, FIELD_LABELS[k], False) for k in employee_columns] + [
        ("leave_type", "نوع الإجازة", False),
        ("leave_start", "من", False),
        ("leave_end", "إلى", False),
        ("calendar_days", "الأيام", True),
        ("charged_days", "أيام الخصم المسجلة" if selection.monthly_leave_status else "الخصم من الرصيد", True),
        ("status", "الحالة", False),
    ]
    rows = _record_rows(employee_map, records, employee_columns, record_columns)
    if selection.monthly_leave_status is not None:
        columns.insert(len(employee_columns), ("employment_status", "حالة الموظف الحالية", False))
        for row in rows:
            status = employee_map[row["employee_id"]].status
            row["employment_status"] = {"active": "نشط", "archived": "غادر"}.get(status, "حالة موظف غير معروفة")
    summary = [
        ("عدد الإجازات", len(rows)),
        (LEAVE_STATUS_LABELS[selection.monthly_leave_status], len(records)) if selection.monthly_leave_status else
        ("مؤكدة", sum(1 for r in records if r.status == "confirmed")),
        ("إجمالي الأيام", sum(clipped_days[r.id] for r in records)),
    ]
    # A drafts-only monthly section lists drafts by design, so it does not warn about them.
    drafts = sum(1 for r in records if r.status == "draft") if selection.monthly_leave_status is None else 0
    warnings = [{"kind": "draft_leave", "count": drafts, "details": ""}] if drafts else []
    return ReportResult(
        report_type=selection.report_type,
        title="تقرير الإجازات",
        period_label=month_label(start) if start.month == end.month and start.year == end.year else f"{start.strftime('%d/%m/%Y')} – {end.strftime('%d/%m/%Y')}",
        start_date=start,
        end_date=end,
        scope_label="", status_label="", employee_count=len({r.employee_id for r in records}),
        columns=columns,
        groups=_group_rows(rows, employee_map),
        totals={"calendar_days": sum(clipped_days[r.id] for r in records), "charged_days": (_monthly_leave_charged_total(charged_here[r.id] for r in records) if selection.monthly_leave_clipping else sum(float(charged_here[r.id] or 0) for r in records))},
        summary=summary,
        comparison=None,
        warnings=warnings,
        generated_at=datetime.now(CAIRO_TZ),
        empty=not rows,
    )


def _build_staff_actions_result(db: Session, selection: ReportSelection, start: date, end: date) -> ReportResult:
    employees = _scoped_employees(db, selection)
    employee_map = {employee.id: employee for employee in employees}
    from datetime import datetime, time as dtime

    records = list(
        db.scalars(
            select(StaffAction)
            .where(
                StaffAction.created_at >= datetime.combine(start, dtime.min, tzinfo=CAIRO_TZ),
                StaffAction.created_at < datetime.combine(end + timedelta(days=1), dtime.min, tzinfo=CAIRO_TZ),
            )
            .where(StaffAction.employee_id.in_(list(employee_map) or [0]))
            .order_by(StaffAction.created_at, StaffAction.id)
        ).all()
    )
    employee_columns = [key for key, _, _ in _ordered_columns(selection, ["employee"])]
    record_columns = [
        ("action_date", lambda r: r.created_at.astimezone(CAIRO_TZ).strftime("%d/%m/%Y")),
        ("kind", lambda r: ACTION_KIND_LABELS.get(r.kind, r.kind)),
        ("title", lambda r: r.title),
        ("amount", lambda r: r.amount),
        ("status", lambda r: ACTION_STATUS_LABELS.get(r.status, r.status)),
    ]
    columns = [(k, FIELD_LABELS[k], False) for k in employee_columns] + [
        ("action_date", "التاريخ", False),
        ("kind", "النوع", False),
        ("title", "البيان", False),
        ("amount", "المبلغ", True),
        ("status", "الحالة", False),
    ]
    rows = _record_rows(employee_map, records, employee_columns, record_columns)
    # Printed money: whole pounds, each approved amount rounded on its own and the total the sum of those
    # printed lines (Mo, 6 Dec 2026 22:17-22:19; applied to this page on 6 Dec, item 2 of his answers).
    approved_amounts = {"reward": [], "sanction": []}
    for record in records:
        if record.status == "approved" and record.kind in approved_amounts:
            approved_amounts[record.kind].append(record.amount or 0)
    summary = [
        ("عدد الإجراءات", len(rows)),
        ("مكافآت مالية معتمدة", f"{fmt_pounds(printed_total(approved_amounts['reward']))} ج.م"),
        ("جزاءات مالية معتمدة", f"{fmt_pounds(printed_total(approved_amounts['sanction']))} ج.م"),
    ]
    drafts = sum(1 for r in records if r.status == "draft")
    warnings = [{"kind": "draft_actions", "count": drafts, "details": ""}] if drafts else []
    # The total row adds up every row on the sheet, drafts included, while the summary above counts approved money
    # only. Two figures side by side with no word saying which is which read as a contradiction, so the total row says
    # what it holds whenever the sheet carries a draft, and stays the plain «الإجمالي» when it does not.
    totals_label = "إجمالي الإجراءات المعروضة (يشمل المسودات)" if drafts else None
    return ReportResult(
        report_type=selection.report_type,
        title="تقرير الجزاءات والمكافآت",
        period_label=month_label(start) if start.month == end.month and start.year == end.year else f"{start.strftime('%d/%m/%Y')} – {end.strftime('%d/%m/%Y')}",
        start_date=start,
        end_date=end,
        scope_label="", status_label="", employee_count=len({r.employee_id for r in records}),
        columns=columns,
        groups=_group_rows(rows, employee_map),
        totals={"amount": printed_total([row["amount"] or 0 for row in rows])},
        summary=summary,
        comparison=None,
        warnings=warnings, totals_label=totals_label,
        generated_at=datetime.now(CAIRO_TZ),
        empty=not rows,
    )


_BUILDERS = {
    REPORT_TYPE_PAYROLL: _build_payroll_result,
    REPORT_TYPE_ATTENDANCE: _build_attendance_result,
    REPORT_TYPE_ADVANCES: _build_advances_result,
    REPORT_TYPE_LEAVE: _build_leave_result,
    REPORT_TYPE_STAFF_ACTIONS: _build_staff_actions_result,
}


class PartialPayrollMonth(ValueError):
    """The chosen period covers part of a month, so the payroll figure would be a whole month under a partial header.

    Mo, 6 Dec 2026 (option 3 of three): refuse a partial month for payroll and make HR choose whole
    months. Attendance columns are not affected: a partial period still cuts attendance to those days.
    """

    def __init__(self, months):
        self.months = tuple(months)
        super().__init__('Payroll needs whole months; the chosen period covers part of a month.')


def months_not_whole(start: date, end: date) -> tuple[str, ...]:
    """The months a period does not cover whole, as YYYY-MM, in order."""
    partial = []
    month = date(start.year, start.month, 1)
    while month <= end:
        last = date(month.year, month.month, monthrange(month.year, month.month)[1])
        if start > month or end < last:
            partial.append(f"{month.year:04d}-{month.month:02d}")
        month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    return tuple(partial)


def partial_payroll_months(selection: ReportSelection, start: date, end: date) -> tuple[str, ...]:
    """The months a payroll report would print whole under a partial header, as YYYY-MM, in order.

    The payroll report is the one that prints a month's pay; an attendance report over part of a month still cuts
    its attendance columns to those days and is not refused.
    """
    if selection.report_type != REPORT_TYPE_PAYROLL:
        return ()
    return months_not_whole(start, end)


def build_report(db: Session, selection: ReportSelection, today: date | None = None, language: str = "ar") -> ReportResult:
    _LANG.set(language)  # the row builders below read it for names and department labels (items K and M)
    if selection.report_type == REPORT_TYPE_COMPREHENSIVE:
        raise ValueError("التقرير الشامل يُصدَّر مباشرة دون معاينة مفصلة.")
    start, end = resolve_period(selection, today)
    # Dates that disagree with the chosen period were dropped in silence: a call asking for December's dates with
    # "this_month" answered November and said nothing (Main, 11 Dec 2026). The dates are the request, so the caller
    # hears about it instead of getting another month.
    if selection.period_choice != "custom" and (selection.start_date or selection.end_date):
        asked = (selection.start_date or start, selection.end_date or end)
        if asked != (start, end):
            raise ValueError(
                "التواريخ المطلوبة تخالف الفترة المختارة. اختر «فترة مخصصة» لاستخدام التواريخ، أو امسح التواريخ لاستخدام الفترة."
            )
    partial = partial_payroll_months(selection, start, end)
    if partial:
        raise PartialPayrollMonth(partial)
    result = _BUILDERS[selection.report_type](db, selection, start, end)
    # Fill scope labels now that departments/employees are known.
    departments = {d.id: d.name for d in db.scalars(select(Department)).all()}
    if selection.employee_id is not None:
        employee = db.get(Employee, selection.employee_id)
        result.scope_label = employee.full_name if employee else "موظف محدد"
    elif selection.department_id is not None:
        result.scope_label = departments.get(selection.department_id, "قسم محدد")
    else:
        result.scope_label = "كل الأقسام"
    # "الكل" beside "كل الأقسام" said the same thing twice and named neither. This segment is the employee-status
    # filter, so it is labelled by what it filters, reusing the existing "كل الحالات" string from the employees
    # status filter (app/templates/employees.html) and its existing translations (app/i18n.py).
    result.status_label = {"active": "النشطون", "all": "كل الحالات", "archived": "المؤرشفون"}[selection.employee_status]
    return result


def report_paper_content(result: ReportResult) -> dict:
    """One scoped content policy for normal print and custom PDF, no DB effects."""
    comparison = result.comparison
    return {
        "comparison_items": comparison["items"] if comparison else [],
        # Which columns are amounts: the page prints a count plain and an amount with separators.
        "money_fields": [key for key, _label, numeric in result.columns if numeric and key in MONEY_FIELDS],
        "comparison_period": comparison["period_label"] if comparison else "",
        "like_for_like": (comparison.get("like_for_like")
                          if comparison and (comparison.get("like_for_like") or {}).get("enabled") else None),
        "components_by_employee": {row["employee_id"]: row["breakdown"] for group in result.groups for row in group["rows"] if row.get("breakdown")},
        "signatures": ("إعداد", "مراجعة"),
    }


def build_custom_workbook(db: Session, selection: ReportSelection, language: str = "ar") -> bytes:
    """Render the selected report as an Excel workbook mirroring the on-screen preview."""
    result = build_report(db, selection, language=language)

    def L(text):
        return _L(text, language)

    rtl = language == "ar"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = L("التقرير")
    sheet.sheet_view.rightToLeft = rtl

    headers = [L(label) for _, label, _ in result.columns]
    title_font = Font(bold=True, size=14)
    # The hotel name is printed as text as well as drawn as the logo: on a sheet whose logo does not survive a copy,
    # the name is the only identification left (batch 50 item 14).
    from app.print_layout import HOTEL_NAME
    # The separator is the middot the register prints, in every language: the em dash sat at mid-height beside
    # the Arabic word and read as a stroke through the title. Wording unchanged.
    hotel_sep = _XLSX_HOTEL_SEP if rtl else _TITLE_SEP
    sheet.append([f"{HOTEL_NAME}{hotel_sep}{L(result.title)}{_TITLE_SEP}{L(result.period_label)}"])
    sheet["A1"].font = title_font
    # A 13pt title needs its row: at the default 15 the row above's border printed across the Arabic title.
    sheet.row_dimensions[1].height = 24
    sheet.append([f"{L('الفترة:')} {result.start_date.strftime('%d/%m/%Y')} {L('إلى')} {result.end_date.strftime('%d/%m/%Y')} · {L(result.scope_label)} · {L(result.status_label)}"])
    _full_width_row(sheet, 2)
    if selection.report_type == REPORT_TYPE_PAYROLL and payroll_has_drafts(db, result.start_date, result.end_date):
        sheet.append([payroll_draft_warning(language)])
        _full_width_row(sheet, sheet.max_row)
    sheet.append(headers)
    header_row = sheet.max_row
    # The header band sits directly under the title block. A blank spacer row here would sit inside the rows that
    # repeat on every printed page, so page two would repeat the title block and a blank line instead of the column
    # header. The gap above the band is height on the row above it instead.
    above = sheet.row_dimensions[header_row - 1]
    above.height = (above.height or 15) + 8
    for cell in sheet[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="24415E")
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # A single group carries no information: the department is already in the subtitle line under the title and in
    # the department column, so no group row is printed for it. A report grouped by department keeps its group row,
    # with a spacer row above it so it does not read as part of the header band.
    show_group_rows = len(result.groups) > 1
    for group in result.groups:
        if show_group_rows:
            sheet.append([])
            sheet.append([L(group["department"])] + [""] * (len(headers) - 1))
            for cell in sheet[sheet.max_row]:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="FAF3E3")
        for row in group["rows"]:
            sheet.append([
                _money_cell(row[key]) if key in MONEY_FIELDS and row.get(key) is not None
                else (float(row[key]) if isinstance(row.get(key), Decimal) else L(row.get(key, "")))
                for key, _, _ in result.columns
            ])
    if result.totals:
        # The label goes in the first column that does not carry a total, so it prints once and never over a figure.
        # When every column carries a total there is no such column: the label then gets its own row above the
        # figures (it could print twice after a zero total, or not at all).
        label_index = next((index for index, (key, _, numeric) in enumerate(result.columns)
                            if not (numeric and key in result.totals)), None)
        totals_row = []
        for index, (key, _, numeric) in enumerate(result.columns):
            if numeric and key in result.totals:
                value = result.totals[key]
                totals_row.append(_money_cell(value) if key in MONEY_FIELDS and value is not None
                                  else (float(value) if isinstance(value, Decimal) else value))
            elif index == label_index:
                totals_row.append(L(result.totals_label or "الإجمالي"))
            else:
                totals_row.append("")
        if label_index is None:
            label_row = [L(result.totals_label or "الإجمالي")] + [""] * (len(result.columns) - 1)
            sheet.append(label_row)
            for cell in sheet[sheet.max_row]:
                cell.font = Font(bold=True)
        sheet.append(totals_row)
        for cell in sheet[sheet.max_row]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="FDF6E4")

    # One number format in the printed reports (item O): thousands separators, and hours as whole
    # numbers. Money keeps two decimals so a half piastre prints 4,900.50, and a column that is not a number (an
    # employee code, a national id) gets no number format at all (item T, 7 Dec 2026).
    column_formats = {}
    for index, (key, _label, numeric) in enumerate(result.columns, start=1):
        if not numeric:
            continue
        # Whole pounds, the same rule the PDF and the register print (Mo's decision, 7 Dec 2026).
        column_formats[index] = "#,##0" if key in MONEY_FIELDS else "#,##0.##"
    for row_cells in sheet.iter_rows():
        for cell in row_cells:
            number_format = column_formats.get(cell.column)
            if number_format and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                cell.number_format = number_format

    header_lines_needed = 1
    for column_cells in sheet.columns:
        max_length = max((_cell_width(cell.value or "") for cell in column_cells), default=10)
        # A header that names a long thing - "إثبات الهوية — الرقم القومي للمصريين، الباسبور للأجانب" - was cut at the
        # 36-character cap, so the printed page stopped mid-sentence in all three languages. The
        # width now follows the header with no cap below 64, and the header cell wraps rather than clipping.
        header_value = str(sheet.cell(row=header_row, column=column_cells[0].column).value or "")
        # Bold header text prints wider than its character count, and a Chinese character is twice as wide as a
        # Latin one, so the width and the height are both counted conservatively.
        header_width = _cell_width(header_value) * 1.1
        width = min(max(max_length + 4, header_width + 2, 12), 64)
        sheet.column_dimensions[get_column_letter(column_cells[0].column)].width = width
        usable = max(width - 2, 1)
        if header_width > usable:
            sheet.cell(row=header_row, column=column_cells[0].column).alignment = Alignment(wrap_text=True, vertical="top")
            # A wrapped header needs the height of its lines, or the second line prints below the header band.
            header_lines_needed = max(header_lines_needed, -(-int(header_width) // int(usable)))
    sheet.row_dimensions[header_row].height = max(15, header_lines_needed * 15 + 4)

    # The rows that repeat on every printed page run from the title to the header row: that range contains the
    # column header and no blank row, so a report that spills onto a second page repeats the title block and the
    # header, never a spacer. Read the header row from here, not from a fixed row number.
    # Every sheet of the workbook gets the logo and the print setup, not only the first (7 Dec 2026, batch 50
    # item 14): the summary and comparison sheets printed with no logo, no A4 and no title rows.
    from app.print_layout import place_xlsx_logo
    for workbook_sheet in workbook.worksheets:
        if workbook_sheet is sheet:
            place_xlsx_logo(workbook_sheet, title_row_logo=True, title_rows=f"1:{header_row}")
        else:
            place_xlsx_logo(workbook_sheet, title_row_logo=True)

    summary_sheet = workbook.create_sheet(L("الملخص"))
    summary_sheet.sheet_view.rightToLeft = rtl
    summary_sheet.append([L("البند"), L("القيمة")])
    for label, value in result.summary:
        summary_sheet.append([L(label), L(str(value))])
    for cell in summary_sheet[1]:
        cell.font = Font(bold=True)
    summary_sheet.column_dimensions["A"].width = 28
    summary_sheet.column_dimensions["B"].width = 24

    if result.comparison:
        cmp_sheet = workbook.create_sheet(L("المقارنة"))
        cmp_sheet.sheet_view.rightToLeft = rtl
        cmp_sheet.append([L("البند"), L("الفترة الحالية"), f"{L('الفترة السابقة')} ({result.comparison['period_label']})", L("التغير")])
        for label, current, previous, pct, is_money in result.comparison["items"]:
            cmp_sheet.append([
                L(label),
                _money_cell(current) if is_money else (float(current) if isinstance(current, Decimal) else current),
                _money_cell(previous) if is_money else (float(previous) if isinstance(previous, Decimal) else previous),
                pct or "—",
            ])
            if is_money:
                cmp_sheet.cell(row=cmp_sheet.max_row, column=2).number_format = "#,##0"
                cmp_sheet.cell(row=cmp_sheet.max_row, column=3).number_format = "#,##0"
        lfl = result.comparison.get("like_for_like")
        if lfl and lfl.get("enabled"):
            cmp_sheet.append([])
            cmp_sheet.append([L("مقارنة مثل بمثل (المستمرون في الفترتين)")])
            cmp_sheet[cmp_sheet.max_row][0].font = Font(bold=True)
            cmp_sheet.append([L("عدد المستمرين"), lfl["continuing_count"]])
            cmp_sheet.append([L("صافي المستمرين — حالية"), _money_cell(lfl["continuing_current_net"])])
            cmp_sheet.append([L("صافي المستمرين — سابقة"), _money_cell(lfl["continuing_previous_net"])])
            for offset in (1, 2):
                cmp_sheet.cell(row=cmp_sheet.max_row + 1 - offset, column=2).number_format = "#,##0"
            cmp_sheet.append([L("التغير مثل بمثل"), lfl["continuing_pct"] or "—"])
            cmp_sheet.append([L("منضمون في الفترة الحالية (عدد / صافي)"), f"{lfl['joiners_count']} / {fmt_pounds(lfl['joiners_net'])}"])
            cmp_sheet.append([L("غير موجودين في الفترة الحالية (عدد / صافيهم السابق)"), f"{lfl['leavers_count']} / {fmt_pounds(lfl['leavers_previous_net'])}"])
            if lfl["still_active_leavers"]:
                cmp_sheet.append([L("تنبيه"), f"{lfl['still_active_leavers']} {L('منهم ما زالوا نشطين؛ قد يعني غيابهم عدم إصدار مسير الفترة بعد.')}"])
        for cell in cmp_sheet[1]:
            cell.font = Font(bold=True)
        for letter in ("A", "B", "C", "D"):
            cmp_sheet.column_dimensions[letter].width = 34

    breakdown_rows = [
        (group["department"], row)
        for group in result.groups
        for row in group["rows"]
        if row.get("breakdown")
    ]
    if breakdown_rows:
        detail_sheet = workbook.create_sheet(L("تفصيل الحساب"))
        detail_sheet.sheet_view.rightToLeft = rtl
        detail_sheet.append([L("القسم"), L("رقم الموظف"), L("اسم الموظف")] + [L(label) for _, label, _ in PAYROLL_BREAKDOWN_DEFS])
        for cell in detail_sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24415E")
        for department, row in breakdown_rows:
            detail_sheet.append(
                [department, row.get("emp_code", ""), row.get("emp_name", "")]
                # Printed money is whole pounds line by line (Mo, 6 Dec 2026 22:17-22:19). The cells held the exact piastre
                # figures under a #,##0 display, so a cell showed 6,000 while holding 5,999.60 and the column's own
                # sum disagreed with what the sheet printed (reviewer, 9 Dec 2026).
                + [float(printed_pounds(value)) for _, value, _ in row["breakdown"]]
            )
        detail_sheet.freeze_panes = "D2"
        for column_cells in detail_sheet.columns:
            # Widths follow the widest cell as it prints: len() counted a CJK header as ten narrow characters, so
            # "按比例折算后基本工资" printed cut on the Chinese data sheet (item B).
            max_length = max((_cell_width(cell.value or "") for cell in column_cells), default=10)
            detail_sheet.column_dimensions[get_column_letter(column_cells[0].column)].width = min(max(max_length + 4, 12), 30)
            if column_cells[0].column >= 4:
                for cell in column_cells[1:]:
                    if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                        cell.number_format = "#,##0"

    if result.warnings:
        warn_sheet = workbook.create_sheet(L("تنبيهات"))
        warn_sheet.sheet_view.rightToLeft = rtl
        for warning in result.warnings:
            warn_sheet.append([_warning_text_ar(warning, language)])
        warn_sheet.column_dimensions["A"].width = 80

    meta_sheet = workbook.create_sheet(L("بيانات الاستخراج"))
    meta_sheet.sheet_view.rightToLeft = rtl
    generated = result.generated_at.strftime('%d/%m/%Y %H:%M') if result.generated_at else ""
    meta_sheet.append([L("وقت استخراج التقرير"), generated])
    meta_sheet.append([_signature_label("إعداد", L, language), ""])
    meta_sheet.append([_signature_label("مراجعة", L, language), ""])
    meta_sheet.column_dimensions["A"].width = 28
    meta_sheet.column_dimensions["B"].width = 30

    neutralize_formula_cells(workbook)  # typed names/departments/reasons are text, never formulas
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


class _NumberedCanvas:
    """Canvas wrapper adding «page X of Y», extraction time, and hotel name to every page."""

    @staticmethod
    def build(font_name: str, footer_text: str, language: str = "ar", cell_renderer=None, pages_sink=None,
              footer_y_mm: float = 7, header_text: str | None = None, header_from_page: int = 2):
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas as pdf_canvas

        class NumberedCanvas(pdf_canvas.Canvas):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._saved_pages = []

            def showPage(self):
                self._saved_pages.append(dict(self.__dict__))
                self._startPage()

            def save(self):
                total = len(self._saved_pages)
                if pages_sink is not None:
                    pages_sink["pages"] = total  # a caller that must fit one page reads this instead of guessing
                # The page's own number comes from the position in the saved stack, not from `_pageNumber`: the
                # register printed «صفحة 2 من 1» on its first page while the second said «2 من 2», because the
                # counter the canvas carries had already moved on when the saved state was drawn (10 Dec 2026).
                # A numbered official sheet cannot number itself wrong.
                for page_index, state in enumerate(self._saved_pages, start=1):
                    self.__dict__.update(state)
                    self._pageNumber = page_index
                    if header_text and page_index >= header_from_page:
                        # A sheet that is read on its own has to name itself. The hotel, the document and the period
                        # were printed in the body of page one only, so a second page arrived with no idea what it
                        # was (reviewer, 10 Dec 2026). One place draws it: this canvas is shared by the
                        # payslip, the payroll register, the employee card, the monthly report and the custom reports.
                        header_y = self._pagesize[1] - 9 * mm
                        self.setFillGray(0.3)
                        if cell_renderer is None:
                            from app.reports import _pdf_cell as header_cell

                            self.setFont(font_name, 7.5)
                            self.drawRightString(self._pagesize[0] - 10 * mm, header_y, header_cell(header_text))
                        else:
                            # The same renderer the footer below uses, so the header is drawn with the font the page
                            # actually embeds. Drawn straight through _pdf_cell, the Chinese header printed its title
                            # and lost the hotel name, the date and the month (reviewer on 36ce4781, through Instinct,
                            # 10 Dec 2026): one line, two renderers, two results.
                            from reportlab.lib.enums import TA_RIGHT
                            from reportlab.lib.styles import ParagraphStyle

                            from app.reports import _cell_paragraph as HeaderParagraph

                            header_style = ParagraphStyle("pageHeader", fontName=font_name, fontSize=7.5, leading=9.5,
                                                          alignment=TA_RIGHT)
                            header_para = HeaderParagraph(cell_renderer(header_text), header_style)
                            header_para.wrap(self._pagesize[0] - 20 * mm, 14 * mm)
                            header_para.drawOn(self, 10 * mm, header_y - header_para.height + 2.2 * mm)
                        self.setStrokeGray(0.75)
                        self.setLineWidth(0.4)
                        self.line(10 * mm, header_y - 2.4 * mm, self._pagesize[0] - 10 * mm, header_y - 2.4 * mm)
                    footer_y = footer_y_mm * mm
                    self.setFont(font_name, 7)
                    self.setFillGray(0.35)
                    from app.reports import _pdf_cell as cell

                    if _BL.get():
                        _tx = {"en": f"Page {self._pageNumber} of {total}", "zh": f"第 {self._pageNumber} 页，共 {total} 页", "ar": f"صفحة {self._pageNumber} من {total}"}
                        page_text = _bl_join([_tx[l] for l in _BL.get()])
                    elif language == "en":
                        page_text = f"Page {self._pageNumber} of {total}"
                    elif language == "zh":
                        page_text = f"第 {self._pageNumber} 页，共 {total} 页"
                    else:
                        page_text = f"صفحة {self._pageNumber} من {total}"
                    if cell_renderer is None:
                        self.drawRightString(self._pagesize[0] - 10 * mm, footer_y, cell(page_text))
                        self.drawString(10 * mm, footer_y, cell(footer_text))
                    else:
                        from app.reports import _cell_paragraph as Paragraph
                        from reportlab.lib.styles import ParagraphStyle
                        for text, x in [(footer_text, 10 * mm), (page_text, self._pagesize[0] - 55 * mm)]:
                            para = Paragraph(cell_renderer(text), ParagraphStyle("monthlyFooter", fontName=font_name, fontSize=7, leading=9))
                            para.wrap(180 * mm, 10 * mm)
                            para.drawOn(self, x, footer_y)
                    super().showPage()
                super().save()

        return NumberedCanvas


def build_custom_pdf(db: Session, selection: ReportSelection, language: str = "ar") -> bytes:
    """Render the selected report as a printable PDF matching the preview."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, SimpleDocTemplate, Spacer, TableStyle
    from app.reports import _cell_paragraph as Paragraph  # RTL line order for Arabic cells
    from app.reports import pdf_direction

    from app.reports import _pdf_cell, _pdf_font_name

    result = build_report(db, selection, language=language)
    paper = report_paper_content(result)

    def L(text):
        return _L(text, language)

    align, halign = pdf_direction(language)
    if language == "zh":
        from app.reports import _pdf_cjk_font_name
        font_name = _pdf_cjk_font_name()
    else:
        font_name = _pdf_font_name()
    if language == "zh":
        from app.reports import _pdf_cell_cjk
        arabic_font = _pdf_font_name()

        def cell_(value):
            return _pdf_cell_cjk(value, arabic_font)
    else:
        cell_ = _pdf_cell
    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle("RPTitle", parent=base_styles["Title"], fontName=font_name, fontSize=15, leading=19, alignment=align, spaceAfter=3 * mm)
    meta_style = ParagraphStyle("RPMeta", parent=base_styles["BodyText"], fontName=font_name, fontSize=9, leading=12, alignment=align, keepWithNext=True)
    cell_style = ParagraphStyle("RPCell", parent=base_styles["BodyText"], fontName=font_name, fontSize=CUSTOM_PDF_CELL_FONT, leading=CUSTOM_PDF_CELL_LEADING, alignment=align, wordWrap=None)  # word-level wrap in all languages: CJK char-wrap splits pre-shaped Arabic mid-word; overlong CJK runs still split via splitLongWords
    # 7.5pt on two lines: at 8pt a narrow column broke "الخصومات والجزاءات" into three fragments.
    header_style = ParagraphStyle("RPHeader", parent=cell_style, fontSize=7.5, leading=8.5, alignment=TA_CENTER, textColor=colors.white)

    column_count = max(1, len(result.columns))
    page_size = landscape(A4)  # A4 everywhere; the columns narrow and wrap rather than move to A3 
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=page_size,
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=8 * mm,
        bottomMargin=8 * mm,
        title=f"{L(result.title)} {L(result.period_label)}",
        author="M.Y. Business Hotel HR System",
    )
    from app.print_layout import pdf_logo

    story = pdf_logo() + [
        Paragraph(cell_(f"{L(result.title)}{_TITLE_SEP}{L(result.period_label)}"), title_style),
        Paragraph(cell_(f"{L('الفترة:')} {result.start_date.strftime('%d/%m/%Y')} {L('إلى')} {result.end_date.strftime('%d/%m/%Y')} · {L(result.scope_label)} · {L(result.status_label)} · {_employee_count_label(result.employee_count, L, language)}"), meta_style),
    ]
    if selection.report_type == REPORT_TYPE_PAYROLL and payroll_has_drafts(db, result.start_date, result.end_date):
        story.append(Paragraph(cell_(payroll_draft_warning(language)), meta_style))
    story.append(Spacer(1, 2 * mm))

    breakdown_spans = []
    table_rows = [[Paragraph(cell_(L(label)), header_style) for _, label, _ in result.columns]]
    for group in result.groups:
        dept_row = [Paragraph(cell_(group["department"]), cell_style)] + [Paragraph("", cell_style)] * (column_count - 1)
        table_rows.append(dept_row)
        for row in group["rows"]:
            table_rows.append([
                Paragraph(cell_(fmt_pounds(row.get(key)) if key in MONEY_FIELDS else (_fmt_count(row.get(key)) if numeric else L(row.get(key, "")))), cell_style)
                for key, _, numeric in result.columns
            ])
            if row.get("breakdown"):
                components = paper["components_by_employee"][row["employee_id"]]
                half = (len(components) + 1) // 2
                component_rows = []
                for index in range(half):
                    cells = []
                    for offset in (0, half):
                        if index + offset < len(components):
                            label, value, _ = components[index + offset]
                            cells.extend([Paragraph(cell_(L(label)), cell_style), Paragraph(cell_(fmt_pounds(value)), cell_style)])
                        else:
                            cells.extend([Paragraph("", cell_style), Paragraph("", cell_style)])
                    component_rows.append(cells)
                width = page_size[0] - document.leftMargin - document.rightMargin - 8
                component_table = LongTable(component_rows, colWidths=[width*.32,width*.18,width*.32,width*.18])
                component_table.setStyle(TableStyle([
                    ("GRID", (0,0), (-1,-1), .2, colors.HexColor("#AAB4BE")),
                    ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
                    ("TOPPADDING", (0,0), (-1,-1), 0.5), ("BOTTOMPADDING", (0,0), (-1,-1), 0.5),
                ]))
                breakdown_spans.append(len(table_rows))
                table_rows.append([component_table] + [""] * (column_count - 1))
    if result.totals:
        # Same rule as the workbook: one label, in the first column without a total, or on its own row when every
        # column carries one.
        label_index = next((index for index, (key, _, numeric) in enumerate(result.columns)
                            if not (numeric and key in result.totals)), None)
        if label_index is None:
            table_rows.append([Paragraph(cell_(L(result.totals_label or "الإجمالي")), cell_style)] + [""] * (column_count - 1))
        totals_cells = []
        for index, (key, _, numeric) in enumerate(result.columns):
            if numeric and key in result.totals:
                totals_cells.append(Paragraph(cell_(fmt_pounds(result.totals[key]) if key in MONEY_FIELDS else _fmt_count(result.totals[key])), cell_style))
            elif index == label_index:
                totals_cells.append(Paragraph(cell_(L(result.totals_label or "الإجمالي")), cell_style))
            else:
                totals_cells.append(Paragraph("", cell_style))
        table_rows.append(totals_cells)

    available_width = page_size[0] - document.leftMargin - document.rightMargin - 8
    table = LongTable(table_rows, colWidths=_detail_col_widths(result.columns, available_width, _all_rows(result)), repeatRows=1, hAlign=halign)
    style = TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24415E")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 0.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5),
    ])
    for index in breakdown_spans:
        style.add("SPAN", (0,index), (-1,index))
        style.add("NOSPLIT", (0,index-1), (-1,index))
    table.setStyle(style)
    story.append(table)

    if result.summary:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(cell_(L("الملخص")), meta_style))
        summary_rows = [[Paragraph(cell_(L(label)), cell_style), Paragraph(cell_(L(str(value))), cell_style)] for label, value in result.summary]
        summary_table = LongTable(summary_rows, colWidths=[available_width * 0.3, available_width * 0.2], hAlign=halign)
        summary_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#FAF3E3")),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
        story.append(summary_table)

    story.append(Spacer(1, 2 * mm))
    story.append(Paragraph(cell_(L("مقارنة بالفترة السابقة")), meta_style))
    if paper["comparison_items"]:
        story.append(Paragraph(cell_(paper["comparison_period"]), meta_style))
        comparison_rows = [[Paragraph(cell_(L(label)), header_style) for label in ("البند", "الفترة الحالية", "الفترة السابقة", "التغير")]]
        comparison_rows += [[Paragraph(cell_(L(label)), cell_style),
                            Paragraph(cell_(fmt_pounds(current) if is_money else _fmt_count(current)), cell_style),
                            Paragraph(cell_(fmt_pounds(previous) if is_money else _fmt_count(previous)), cell_style),
                            Paragraph(cell_(pct or "—"), cell_style)]
                           for label, current, previous, pct, is_money in paper["comparison_items"]]
        comparison_table = LongTable(comparison_rows, colWidths=[available_width*.28, available_width*.24, available_width*.24, available_width*.24], repeatRows=1)
        comparison_table.setStyle(TableStyle([("GRID", (0,0), (-1,-1), .25, colors.HexColor("#AAB4BE")), ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#24415E")), ("TOPPADDING", (0,0), (-1,-1), 1), ("BOTTOMPADDING", (0,0), (-1,-1), 1)]))
        story.append(comparison_table)
    else:
        story.append(Paragraph(cell_(L("لا توجد بيانات كافية للمقارنة في الفترة السابقة.")), meta_style))
    if paper["like_for_like"]:
        lfl = paper["like_for_like"]
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(cell_(f"{L('مقارنة مثل بمثل مع الفترة السابقة')} ({paper['comparison_period']})"), meta_style))
        lfl_rows = [
            [Paragraph(cell_(L("المستمرون في الفترتين")), cell_style), Paragraph(cell_(str(lfl["continuing_count"])), cell_style)],
            [Paragraph(cell_(L("صافي المستمرين — الفترة الحالية")), cell_style), Paragraph(cell_(fmt_pounds(lfl["continuing_current_net"])), cell_style)],
            [Paragraph(cell_(L("صافي المستمرين — الفترة السابقة")), cell_style), Paragraph(cell_(fmt_pounds(lfl["continuing_previous_net"])), cell_style)],
            [Paragraph(cell_(L("التغير مثل بمثل")), cell_style), Paragraph(cell_(lfl["continuing_pct"] or "—"), cell_style)],
            [Paragraph(cell_(L("منضمون في الفترة الحالية")), cell_style), Paragraph(cell_(f"{lfl['joiners_count']} · {L('صافي')} {fmt_pounds(lfl['joiners_net'])}"), cell_style)],
            [Paragraph(cell_(L("غير موجودين في الفترة الحالية")), cell_style), Paragraph(cell_(f"{lfl['leavers_count']} · {L('صافيهم السابق')} {fmt_pounds(lfl['leavers_previous_net'])}"), cell_style)],
        ]
        lfl_table = LongTable(lfl_rows, colWidths=[available_width * 0.3, available_width * 0.25], hAlign=halign)
        lfl_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#FAF3E3")),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
        story.append(lfl_table)
        if lfl["still_active_leavers"]:
            story.append(Paragraph(cell_(f"{L('تنبيه:')} {lfl['still_active_leavers']} {L('ممن لا يظهرون في الفترة الحالية ما زالوا نشطين؛ قد يعني ذلك عدم إصدار مسير الفترة بعد وليس مغادرتهم.')}"), meta_style))

    if result.warnings:
        story.append(Spacer(1, 2 * mm))
        for warning in result.warnings:
            story.append(Paragraph(cell_(f"{L('تنبيه:')} {_warning_text_ar(warning, language)}"), meta_style))

    story.append(Spacer(1, 10 * mm))
    signature_rows = [[Paragraph(cell_(_signature_line(label, L, language)), meta_style) for label in paper["signatures"]]]
    signature_table = LongTable(signature_rows, colWidths=[available_width / len(paper["signatures"])] * len(paper["signatures"]), hAlign=halign)
    signature_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    story.append(signature_table)

    generated = result.generated_at.strftime("%d/%m/%Y %H:%M") if result.generated_at else ""
    footer_text = f"M.Y. Business Hotel{_TITLE_SEP}{_bl_plain([_L_single('استُخرج في:', l) for l in _BL.get()]) if _BL.get() else L('استُخرج في:')} {generated}"
    from app.reports import build_document
    header_text = f"M.Y. Business Hotel{_TITLE_SEP}{_bl_plain([_L_single('التقرير الشهري', l) for l in _BL.get()]) if _BL.get() else L('التقرير الشهري')}{_TITLE_SEP}{paper.get('comparison_period') or ''}"
    build_document(document, story, canvasmaker=_NumberedCanvas.build(font_name, footer_text, language, cell_ if language == "zh" else None,
                                                                     header_text=header_text))
    return output.getvalue()


def list_presets(db: Session) -> list[ReportPreset]:
    return list(db.scalars(select(ReportPreset).order_by(ReportPreset.name)).all())


def save_preset(db: Session, name: str, config: dict, created_by: str, existing_check=None) -> ReportPreset:
    """Create or replace a preset by name. existing_check(stored_config) must raise
    if the caller may not replace the stored config; it runs on the row locked
    (SELECT ... FOR UPDATE) in this same transaction, so the stored config cannot
    change between the check and the write."""
    name = name.strip()
    if not name:
        raise ValueError("اسم الاختيار مطلوب.")
    if len(name) > 120:
        raise ValueError("اسم الاختيار طويل جدًا.")
    payload = json.dumps(config, ensure_ascii=False)
    for _ in range(2):
        existing = db.scalar(
            select(ReportPreset).where(ReportPreset.name == name)
            .with_for_update().execution_options(populate_existing=True)
        )
        if existing is not None:
            if existing_check is not None:
                existing_check(preset_config(existing))
            existing.config = payload
            existing.created_by = created_by
            return existing
        try:
            with db.begin_nested():
                preset = ReportPreset(name=name, config=payload, created_by=created_by)
                db.add(preset)
                db.flush()
            return preset
        except IntegrityError:
            continue  # lost the create race: re-read the winner and re-check
    raise ValueError("تعذر حفظ الاختيار الآن، حاول مرة أخرى.")


def delete_preset(db: Session, preset_id: int, existing_check=None) -> bool:
    preset = db.scalar(
        select(ReportPreset).where(ReportPreset.id == preset_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if preset is None:
        return False
    if existing_check is not None:
        existing_check(preset_config(preset))
    db.delete(preset)
    return True


def load_preset(db: Session, preset_id: int) -> ReportPreset | None:
    return db.get(ReportPreset, preset_id)


def preset_config(preset: ReportPreset) -> dict:
    try:
        config = json.loads(preset.config or "{}")
    except (TypeError, ValueError):
        return {}
    return config if isinstance(config, dict) else {}


# Monthly report (approved UI batch): a ready monthly PDF with 11 selectable
# options. Options 1-7 are content sections, 8-9 six-month charts, and 10-11
# modifiers (previous-month comparison, department grouping). The existing
# custom report flow is untouched; this builder composes the same build_report
# engine into one document.
MONTHLY_OPTION_LABELS = {
    1: "ملخص الرواتب",
    2: "تفاصيل الرواتب",
    3: "ملخص الحضور",
    4: "تفاصيل الحضور",
    5: "السلف",
    6: "الجزاءات والمكافآت",
    7: "الإجازات",
    8: "رسم إجمالي صافي الرواتب — آخر 6 أشهر",
    9: "رسم الحضور والغياب — آخر 6 أشهر",
    10: "مقارنة بالشهر السابق",
    11: "تجميع حسب القسم",
}
MONTHLY_ALL_OPTIONS = set(MONTHLY_OPTION_LABELS)
# Content option -> report type, for role scoping (charts inherit their type).
MONTHLY_OPTION_TYPE = {
    1: REPORT_TYPE_PAYROLL,
    2: REPORT_TYPE_PAYROLL,
    3: REPORT_TYPE_ATTENDANCE,
    4: REPORT_TYPE_ATTENDANCE,
    5: REPORT_TYPE_ADVANCES,
    6: REPORT_TYPE_STAFF_ACTIONS,
    7: REPORT_TYPE_LEAVE,
    8: REPORT_TYPE_PAYROLL,
    9: REPORT_TYPE_ATTENDANCE,
}
_MONTHLY_PAYROLL_SUMMARY_FIELDS = {"emp_name", "emp_code", "pay_net"}
_MONTHLY_PAYROLL_DETAIL_FIELDS = {
    "emp_name", "emp_code", "emp_department", "pay_basic", "pay_allowances",
    "pay_deductions", "pay_advances", "pay_net", "pay_work_days",
}
_MONTHLY_ATTENDANCE_SUMMARY_FIELDS = {"emp_name", "emp_code", "att_present", "att_absent"}
_MONTHLY_ATTENDANCE_DETAIL_FIELDS = {
    "emp_name", "emp_code", "emp_department",
    "att_present", "att_absent", "att_late", "att_overtime",
}
_MONTHLY_SECTION_FIELDS = {
    1: _MONTHLY_PAYROLL_SUMMARY_FIELDS,
    2: _MONTHLY_PAYROLL_DETAIL_FIELDS,
    3: _MONTHLY_ATTENDANCE_SUMMARY_FIELDS,
    4: _MONTHLY_ATTENDANCE_DETAIL_FIELDS,
}


def monthly_options_for_types(allowed_types: set[str] | None) -> set[int]:
    """Options whose underlying report type is allowed; 10/11 are modifiers."""
    data_options = {
        option for option, report_type in MONTHLY_OPTION_TYPE.items()
        if allowed_types is None or report_type in allowed_types
    }
    if not data_options:
        return set()
    return data_options | {10, 11}


def _monthly_six_month_series(db: Session, month_start: date, report_type: str) -> list[tuple[str, float | None]]:
    """Six months ending at month_start. Payroll-derived series (net pay and
    absence days) return None for a month with no approved/closed run: a
    missing run is no-data, not a truthful zero. The attendance series has its
    own payroll-independent source (approved daily records) and always renders."""
    series: list[tuple[str, float | None]] = []
    for offset in range(-5, 1):
        start = _add_months(month_start, offset)
        end = _add_months(month_start, offset + 1)
        if report_type == REPORT_TYPE_PAYROLL:
            has_run = db.scalar(
                select(func.count(PayrollRun.id)).where(
                    PayrollRun.status.in_(["approved", "closed"]),
                    PayrollRun.period_start >= start,
                    PayrollRun.period_start < end,
                )
            ) or 0
            if not has_run:
                series.append((start.strftime("%m/%Y"), None))
                continue
            value = db.scalar(
                select(func.coalesce(func.sum(PayrollItem.net_pay), 0))
                .select_from(PayrollItem)
                .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
                .where(
                    PayrollRun.status.in_(["approved", "closed"]),
                    PayrollRun.period_start >= start,
                    PayrollRun.period_start < end,
                )
            ) or 0
            series.append((start.strftime("%m/%Y"), float(value)))
        elif report_type == "absence":
            has_run = db.scalar(
                select(func.count(PayrollRun.id)).where(
                    PayrollRun.status.in_(["approved", "closed"]),
                    PayrollRun.period_start >= start,
                    PayrollRun.period_start < end,
                )
            ) or 0
            if not has_run:
                series.append((start.strftime("%m/%Y"), None))
                continue
            value = db.scalar(
                select(func.coalesce(func.sum(PayrollItem.absence_days), 0))
                .select_from(PayrollItem)
                .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
                .where(
                    PayrollRun.status.in_(["approved", "closed"]),
                    PayrollRun.period_start >= start,
                    PayrollRun.period_start < end,
                )
            ) or 0
            series.append((start.strftime("%m/%Y"), float(value)))
        else:
            value = db.scalar(
                select(func.count(AttendanceDailyRecord.id)).where(
                    AttendanceDailyRecord.status == "approved",
                    AttendanceDailyRecord.worked_minutes > 0,
                    AttendanceDailyRecord.work_date >= start,
                    AttendanceDailyRecord.work_date < end,
                )
            ) or 0
            series.append((start.strftime("%m/%Y"), float(value)))
    return series


def _monthly_chart_drawing(series: list[tuple[str, float]], bar_color_hex: str, ltr: bool = False):
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib import colors as _colors

    width, height, chart_h, base_y = 520, 170, 120, 30
    drawing = Drawing(width, height)
    maximum = max((value for _, value in series if value is not None), default=0) or 1
    slot = width / max(1, len(series))
    bar_w = min(48, slot * 0.6)
    for index, (label, value) in enumerate(series):
        # RTL (Arabic): oldest month at the right. LTR (EN/ZH): oldest at the left.
        x = (index * slot if ltr else width - (index + 1) * slot) + (slot - bar_w) / 2
        drawing.add(String(x + bar_w / 2, base_y - 12, label, fontName="Helvetica", fontSize=8, textAnchor="middle"))
        if value is None:  # no approved run this month: a gap, not a zero
            continue
        bar_h = (value / maximum) * chart_h if value > 0 else 0.0
        drawing.add(Rect(x, base_y, bar_w, bar_h, fillColor=_colors.HexColor(bar_color_hex), strokeColor=None))
        drawing.add(String(x + bar_w / 2, base_y + bar_h + 4, ("%0.0f" % value), fontName="Helvetica", fontSize=7, textAnchor="middle"))
    return drawing


def _leave_type_label(item, language: str) -> str:
    """The leave type's name in the printed language, or a marked gap in that language.

    A type stored without its English or Chinese name prints that language's "translation missing" marker and the type
    id, so the gap is visible and the row is still identifiable. Arabic never leaks into an English or Chinese page
    (the marker must return, and the test must not be changed to accept Arabic).
    """
    if language == "ar":
        return item.name_ar
    stored = (item.name_en if language == "en" else getattr(item, "name_zh", "")) or ""
    stored = stored.strip()
    if stored:
        return stored
    from app.i18n import translate_text
    return f"{translate_text('ترجمة نوع الإجازة غير متاحة', language)} [{item.id}]"


def _monthly_leave_charged_total(values) -> Decimal:
    """Exact report-only sum within the existing leave arithmetic resource envelope.

    No float conversion or inherited Decimal context may change stored charge days.
    Unsupported spans refuse rather than silently round. Custom totals are unchanged.
    """
    from app.leave_balance_rules import exact_day_difference

    total = Decimal(0)
    for value in values:
        total = exact_day_difference(total, Decimal(value or 0).copy_negate())
    return total


def _monthly_leave_aggregate(db: Session, start: date, end: date, *, all_statuses: bool = False, language: str = "ar") -> list[dict]:
    """Leave totals per type, optionally split by status, without employee identity.

    The assistant scope covers leave/balances visibility only; per-employee
    leave records stay with the roles that already have the custom leave report.
    """
    from .models import LeaveRecord as _LeaveRecord, LeaveType as _LeaveType

    records = list(
        db.scalars(
            select(_LeaveRecord)
            .where(
                *([] if all_statuses else [_LeaveRecord.status == "confirmed"]),
                _LeaveRecord.start_date <= end,
                _LeaveRecord.end_date >= start,
            )
        ).all()
    )
    type_names = {item.id: _leave_type_label(item, language) for item in db.scalars(select(_LeaveType)).all()}
    buckets: dict[int | tuple[int, str], dict] = {}
    for record in records:
        bucket = buckets.setdefault(
            (record.leave_type_id, record.status) if all_statuses else record.leave_type_id,
            {"leave_type": type_names.get(record.leave_type_id, "—"), "count": 0, "days": Decimal(0), "charged": Decimal(0),
             **({"status": record.status} if all_statuses else {})},
        )
        bucket["count"] += 1
        # Writer default / not verified (older note dated 2026-11-23): a leave spanning months shows each month's
        # own calendar days in that month's report; the admin-entered charged
        # days count once, in the month the leave starts. Report-only.
        overlap_days = (min(record.end_date, end) - max(record.start_date, start)).days + 1
        bucket["days"] += Decimal(overlap_days)
        if record.start_date >= start:
            bucket["charged"] = (_monthly_leave_charged_total((bucket["charged"], record.charged_days)) if all_statuses else bucket["charged"] + Decimal(record.charged_days or 0))
    return sorted(buckets.values(), key=lambda row: (row["leave_type"], row.get("status", "")))


def _payroll_month_summary(db: Session, start: date, end: date) -> dict:
    """Totals-only payroll summary for one month (summary option, not detail).

    Source matches the monthly charts: approved/closed runs only. The custom
    report engine keeps its own semantics; this helper is wrapper-only.
    """
    from sqlalchemy import select as _select
    from .models import Employee as _Employee, PayrollRun as _PayrollRun

    employee_ids = list(db.scalars(_select(_Employee.id)).all())

    def items_for(period_start: date, period_end: date):
        return list(
            db.scalars(
                _select(PayrollItem)
                .join(_PayrollRun, PayrollItem.payroll_run_id == _PayrollRun.id)
                .where(
                    _PayrollRun.status.in_(["approved", "closed"]),
                    _PayrollRun.period_start <= period_end,
                    _PayrollRun.period_end >= period_start,
                )
                .where(PayrollItem.employee_id.in_(employee_ids))
            ).all()
        )

    def totals(items) -> dict:
        # Every figure is the sum of what each employee's row prints, never the exact sum rounded once: two rows of
        # 6,000.60 print 6,001 each, so the page says 12,002 while an exact sum rounded once would say 12,001 (item 4,
        # 11 Dec 2026). The allowance figure used to be `earnings - base`, and both sides were printed totals, so the
        # subtraction absorbed each row's whole-pound rounding: the summary printed allowances 452 where the details
        # sheet prints 450, and then it did not close (19,900 + 452 = 20,352 against a printed net of 20,351). It is
        # now the sum of the printed allowance figures, the same line the details sheet prints, and the pound the
        # rounding moves has a line of its own.
        from app.allowance_catalog import total as allowance_total

        per_employee: dict[int, dict] = {}
        for i in items:
            row = per_employee.setdefault(i.employee_id, {"base": Decimal(0), "allowances": Decimal(0),
                                                          "deductions": Decimal(0), "advances": Decimal(0),
                                                          "carried": Decimal(0), "net": Decimal(0)})
            row["base"] += i.base_salary
            # The same non-base earnings the details sheet adds into its allowance figure (line ~1057).
            row["allowances"] += (
                allowance_total(i) + i.attendance_bonus + i.performance_bonus + i.occupancy_bonus
                + i.overtime_amount + i.other_bonus + i.staff_reward_amount + (i.leave_cash_amount or 0)
            )
            row["deductions"] += _item_deductions(i, include_advances=False)
            row["advances"] += i.advance_deduction
            row["carried"] += i.carried_out_amount or 0
            row["net"] += i.net_pay

        printed = {key: printed_total([row[key] for row in per_employee.values()])
                   for key in ("base", "allowances", "deductions", "advances", "carried", "net")}
        # The register's own equation (app.print_amounts.rounding_gap): earnings - deductions - advances + carried
        # + gap = printed net. The gap is the pounds whole-pound printing moved on these lines; a bigger difference is
        # a disagreement the register and the payslip refuse, so it is refused here too instead of printing under the
        # name "rounding".
        gap = rounding_gap(printed["net"], printed["base"] + printed["allowances"],
                           printed["deductions"] + printed["advances"], printed["carried"])
        # A gap the rounding cannot explain is not rounding, and printing it under that name would be a lie: the
        # details sheet refuses the same way (ReportBreakdownDoesNotAddUp), so the summary refuses with the same
        # sentence instead of printing a document nobody can read across.
        # Each printed figure can be off by half a pound, and the summary prints one set of figures per employee row,
        # so the limit counts the figures that carry money across the rows - not the five summary lines.
        figures_carrying_an_amount = sum(
            1 for row in per_employee.values() for key in ("base", "allowances", "deductions", "advances", "carried")
            if row[key] != 0)
        limit = Decimal(figures_carrying_an_amount) / 2
        if abs(gap) > limit:
            # Name the row that breaks it, not just the month: the owner has to know whose payslip to open.
            offender, offender_gap = None, gap
            for employee_id, row in per_employee.items():
                figures = sum(1 for key in ("base", "allowances", "deductions", "advances", "carried") if row[key] != 0)
                row_gap = rounding_gap(printed_pounds(row["net"]),
                                       printed_pounds(row["base"]) + printed_pounds(row["allowances"]),
                                       printed_pounds(row["deductions"]) + printed_pounds(row["advances"]),
                                       printed_pounds(row["carried"]))
                if abs(row_gap) > Decimal(figures) / 2:
                    offender, offender_gap = employee_id, row_gap
                    break
            code = next((i.employee_code_snapshot for i in items if i.employee_id == offender), None) if offender else None
            raise ReportBreakdownDoesNotAddUp(
                f"the month summary is {gap} off the printed net; whole-pound rounding explains at most {limit}",
                employee=code or "?", gap=offender_gap, limit=limit)
        return {
            **printed,
            "gap": gap,
            "employees": len(per_employee),
        }

    def by_department(items) -> list[dict]:
        # The row prints the department in the report's language, not the Arabic snapshot (the
        # English and Chinese monthly pages carried "الصيانة"). Grouping stays by the snapshot so the totals do not
        # split when two spellings of one department exist.
        from app.localized_names import item_department

        buckets: dict[str, dict] = {}
        for item in items:
            bucket = buckets.setdefault(
                item.department_name_snapshot,
                {"department": item_department(item, _LANG.get()), "net": Decimal(0), "employees": set()},
            )
            # The distribution line prints whole pounds beside the department's rows, so it adds printed pounds too.
            bucket["net"] += printed_pounds(item.net_pay)
            bucket["employees"].add(item.employee_id)
        return [
            {"department": b["department"], "net": b["net"], "employees": len(b["employees"])}
            for b in sorted(buckets.values(), key=lambda row: row["department"])
        ]

    current_items = items_for(start, end)
    prev_start, prev_end = _previous_calendar_month(start, end)
    previous_items = items_for(prev_start, prev_end)
    return {
        "current": totals(current_items),
        "previous": totals(previous_items),
        "current_approved_runs": db.scalar(select(func.count(PayrollRun.id)).where(
            PayrollRun.status.in_(("approved", "closed")),
            PayrollRun.period_start <= end, PayrollRun.period_end >= start)) or 0,
        "current_items": len(current_items),
        "period_label": f"{prev_start.strftime('%d/%m/%Y')} – {prev_end.strftime('%d/%m/%Y')}",
        "by_department": by_department(current_items),
    }


def _monthly_chart_drawing_grouped(
    series_a: list[tuple[str, float | None]],
    series_b: list[tuple[str, float | None]],
    color_a_hex: str,
    color_b_hex: str,
    legend_a: str,
    legend_b: str,
    ltr: bool = False,
):
    """Two series per month (attendance vs absence), with legend and values."""
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib import colors as _colors

    width, height, chart_h, base_y = 520, 170, 120, 30
    drawing = Drawing(width, height)
    maximum = max([v for _, v in series_a if v is not None] + [v for _, v in series_b if v is not None] + [0]) or 1
    slot = width / max(1, len(series_a))
    bar_w = min(22, slot * 0.28)
    for index, (label, value) in enumerate(series_a):
        # RTL (Arabic): oldest month at the right. LTR (EN/ZH): oldest at the left.
        center = (index * slot if ltr else width - (index + 1) * slot) + slot / 2
        x_a, x_b = center - bar_w - 1.5, center + 1.5
        h_a = (value / maximum) * chart_h if value else 0.0
        v_b = series_b[index][1]
        h_b = (v_b / maximum) * chart_h if v_b else 0.0
        if value is not None:  # attendance always renders from its own source
            drawing.add(Rect(x_a, base_y, bar_w, h_a, fillColor=_colors.HexColor(color_a_hex), strokeColor=None))
        if v_b is not None:  # absence: gap when the month has no approved run
            drawing.add(Rect(x_b, base_y, bar_w, h_b, fillColor=_colors.HexColor(color_b_hex), strokeColor=None))
        if value is not None:
            drawing.add(String(x_a + bar_w / 2, base_y + h_a + 3, ("%0.0f" % value), fontName="Helvetica", fontSize=6.5, textAnchor="middle"))
        if v_b is not None:
            drawing.add(String(x_b + bar_w / 2, base_y + h_b + 3, ("%0.0f" % v_b), fontName="Helvetica", fontSize=6.5, textAnchor="middle"))
        drawing.add(String(center, base_y - 12, label, fontName="Helvetica", fontSize=8, textAnchor="middle"))
    return drawing


def _cell_width(text) -> float:
    """Width of a cell string in Excel column units, counted conservatively.

    print_layout.display_width is calibrated to the PDF fonts; bold header text and the fallback fonts the Excel
    sheets render with are wider, so column widths and header row heights are sized from this count instead:
    Arabic and Latin 1.0 per character, CJK 2.0.
    """
    return sum(2.0 if ord(char) >= 0x2E80 else 1.0 for char in str(text))


def _flatten_groups(groups: list[dict]) -> list[dict]:
    """Grouping modifier off: merge department groups into one all-departments table.

    The label is the approved "كل الأقسام" string, translated by L() where it prints, so the English and
    Chinese workbooks no longer carry the bare Arabic "الكل" group row.
    """
    merged_rows = [row for group in groups for row in group["rows"]]
    return [{"department": "كل الأقسام", "rows": merged_rows}] if merged_rows else []


def monthly_date_bounds(month_start: date, options: set[int]) -> tuple[date, date]:
    """Validate only the calendar arithmetic used by the selected monthly paths.

    No arbitrary business-date cutoff. A selected comparison/trend must have
    representable predecessor months and every report needs an exclusive end.
    """
    start = month_start.replace(day=1)
    try:
        end = _add_months(start, 1) - timedelta(days=1)
        if set(options) & {8, 9}:
            _add_months(start, -5)
        elif set(options) & {1, 2, 3, 4}:
            _add_months(start, -1)
    except (ValueError, OverflowError):
        raise ValueError("اختر شهرًا صالحًا للتقرير الشهري.") from None
    return start, end


def build_monthly_pdf(db: Session, month_start: date, options: set[int], language: str = "ar", aggregate_leave: bool = False) -> bytes:
    """Render the approved monthly report: one PDF with the chosen sections.

    Options outside 1-11 are rejected by the caller. The month is explicit —
    no automatic period guessing — and nothing here schedules or sends anything.
    """
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, LongTable, PageBreak, SimpleDocTemplate, Spacer, TableStyle
    from app.reports import _cell_paragraph as Paragraph  # RTL line order for Arabic cells
    from app.reports import pdf_direction

    from app.reports import _pdf_cell, _pdf_font_name

    unknown = set(options) - MONTHLY_ALL_OPTIONS
    if unknown or not options:
        raise ValueError("خيارات التقرير الشهري غير صالحة.")
    month_start, month_end = monthly_date_bounds(month_start, options)
    _LANG.set(language)  # the department rows and names read it; the monthly builders did not set it before

    def L(text):
        return _L(text, language)

    if language == "zh":
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from pathlib import Path
        font_name = "MYHotelMonthlyCJK"
        if font_name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(font_name, str(Path(__file__).parent / "static/fonts/DroidSansFallbackFull.ttf")))
    else:
        font_name = _pdf_font_name()
    if language == "zh":
        arabic_font = _pdf_font_name()

        def cell_(value):
            import re
            from xml.sax.saxutils import escape
            text = "" if value is None else str(value)
            if "\ue000" in text or "\u2063" in text:  # bilingual build: split the two languages and order them
                from app.reports import _pdf_cell_cjk
                return _pdf_cell_cjk(text, arabic_font)
            parts = re.split(r"([\u3000-\u303f\u3400-\u9fff\uff00-\uffef]+)", text)
            return "".join(escape(part) if re.fullmatch(r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]+", part) else
                           '<font name="' + arabic_font + '">' + _pdf_cell(part) + '</font>'
                           for part in parts if part)
    else:
        cell_ = _pdf_cell
    align, halign = pdf_direction(language)
    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle("MRTitle", parent=base_styles["Title"], fontName=font_name, fontSize=16, leading=20, alignment=align, spaceAfter=3 * mm)
    section_style = ParagraphStyle("MRSection", parent=base_styles["Heading2"], fontName=font_name, fontSize=13, leading=17, alignment=align, spaceAfter=2 * mm)
    meta_style = ParagraphStyle("MRMeta", parent=base_styles["BodyText"], fontName=font_name, fontSize=9, leading=12, alignment=align)
    cell_style = ParagraphStyle("MRCell", parent=base_styles["BodyText"], fontName=font_name, fontSize=7.5, leading=9.5, alignment=align, wordWrap=None)  # word-level wrap in all languages: CJK char-wrap splits pre-shaped Arabic mid-word; overlong CJK runs still split via splitLongWords
    header_style = ParagraphStyle("MRHeader", parent=cell_style, fontSize=8, leading=10, alignment=TA_CENTER, textColor=colors.white)

    page_size = landscape(A4)
    output = BytesIO()
    month_label_text = month_start.strftime("%m/%Y")
    document = SimpleDocTemplate(
        output,
        pagesize=page_size,
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=f"{L('التقرير الشهري')} {month_label_text}",
        author="M.Y. Business Hotel HR System",
    )
    available_width = page_size[0] - document.leftMargin - document.rightMargin
    from app.print_layout import pdf_logo

    story = pdf_logo() + [
        Paragraph(cell_(f"{L('التقرير الشهري')}{_TITLE_SEP}{month_label_text}"), title_style),
        Paragraph(cell_(f"{L('الفترة:')} {month_start.strftime('%d/%m/%Y')} {L('إلى')} {month_end.strftime('%d/%m/%Y')}"), meta_style),
        Paragraph(cell_(f"{L('الأقسام المختارة:')} " + list_sep(language).join(L(MONTHLY_OPTION_LABELS[o]) for o in sorted(options) if o in MONTHLY_OPTION_LABELS)), meta_style),
        Spacer(1, 4 * mm),
    ]
    compare = 10 in options
    grouped = 11 in options
    first_section = True

    def render_result(result, approved_note: bool = False, extra_note: str | None = None):
        nonlocal first_section
        if not first_section:
            story.append(PageBreak())
        first_section = False
        story.append(Paragraph(cell_(" · ".join(L(part) for part in result.title.split(" · "))), section_style))
        story.append(Paragraph(cell_(f"{L(result.period_label)} · {L(result.scope_label)} · {L(result.status_label)} · {_employee_count_label(result.employee_count, L, language)}"), meta_style))
        if approved_note:
            story.append(Paragraph(cell_(L("يعرض المعتمد فقط")), meta_style))
        if extra_note:
            story.append(Paragraph(cell_("\n".join(L(line) for line in extra_note.splitlines())), meta_style))
        story.append(Spacer(1, 2 * mm))
        groups = result.groups if grouped else _flatten_groups(result.groups)
        column_count = max(1, len(result.columns))
        table_rows = [[Paragraph(cell_(L(label)), header_style) for _, label, _ in result.columns]]
        for group in groups:
            dept_row = [Paragraph(cell_(L(group["department"])), cell_style)] + [Paragraph("", cell_style)] * (column_count - 1)
            table_rows.append(dept_row)
            for row in group["rows"]:
                table_rows.append([
                    Paragraph(cell_(fmt_pounds(row.get(key)) if key in MONEY_FIELDS else (_fmt_count(row.get(key)) if numeric else L(row.get(key, "")))), cell_style)
                    for key, _, numeric in result.columns
                ])
        if result.totals:
            from app.print_amounts import printed_total as _printed_total
            all_rows = [row for group in groups for row in group["rows"]]

            def printed_or_total(key):
                # The total is the sum of the printed lines, never the exact sum rounded once (Mo, 6 Dec 2026 22:17-22:19, and
                # 7 Dec 2026: 100.50 twice printed 202 in the rows and 201 in the total).
                values = [row.get(key) for row in all_rows if row.get(key) is not None]
                return _printed_total(values) if values else result.totals[key]

            totals_cells = []
            first = True
            for key, _, numeric in result.columns:
                if numeric and key in result.totals:
                    totals_cells.append(Paragraph(cell_(fmt_pounds(printed_or_total(key)) if key in MONEY_FIELDS else _fmt_count(printed_or_total(key))), cell_style))
                elif first:
                    totals_cells.append(Paragraph(cell_(L(result.totals_label or "الإجمالي")), cell_style))
                    first = False
                else:
                    totals_cells.append(Paragraph("", cell_style))
            table_rows.append(totals_cells)
        table = LongTable(table_rows, colWidths=_detail_col_widths(result.columns, available_width, _all_rows(result)), repeatRows=1, hAlign=halign)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24415E")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        story.append(table)
        if result.summary:
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph(cell_(L("الملخص")), meta_style))
            summary_rows = [[Paragraph(cell_(L(label)), cell_style), Paragraph(cell_(L(str(value))), cell_style)] for label, value in result.summary]
            summary_table = LongTable(summary_rows, colWidths=[available_width * 0.3, available_width * 0.2], hAlign=halign)
            summary_table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#FAF3E3")),
            ]))
            story.append(summary_table)
        if compare:
            if result.comparison and result.comparison.get("items"):
                story.append(Spacer(1, 3 * mm))
                story.append(Paragraph(cell_(f"{L('مقارنة بالشهر السابق')} ({result.comparison['period_label']})"), meta_style))
                comparison_rows = [[Paragraph(cell_(L(label)), header_style) for label in
                                    ("البند", "الشهر الحالي", "الشهر السابق", "التغير")]]
                for label, current, previous, change, is_money in result.comparison["items"]:
                    comparison_rows.append([Paragraph(cell_(L(label)), cell_style),
                                            # The report page prints money in whole pounds, the same rule the table
                                            # above this block and the Excel follow; two decimals here made the same
                                            # figure read two ways on one page (10 Dec 2026).
                                            Paragraph(cell_(fmt_pounds(current) if is_money else _fmt_count(current)), cell_style),
                                            Paragraph(cell_(fmt_pounds(previous) if is_money else _fmt_count(previous)), cell_style),
                                            Paragraph(cell_(change or "—"), cell_style)])
                comparison_table = LongTable(comparison_rows, colWidths=[available_width * 0.25] * 4, hAlign=halign)
                comparison_table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24415E")),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]))
                story.append(comparison_table)
            else:
                story.append(Paragraph(cell_(L("مقارنة الشهر السابق غير متاحة لهذا القسم أو لا توجد بيانات سابقة قابلة للمقارنة.")), meta_style))
        if compare and result.comparison and result.comparison.get("like_for_like"):
            lfl = result.comparison["like_for_like"]
            story.append(Spacer(1, 3 * mm))
            lfl_heading = Paragraph(cell_(f"{L('مقارنة مثل بمثل مع الفترة السابقة')} ({result.comparison['period_label']})"), meta_style)
            lfl_rows = [
                [Paragraph(cell_(L("المستمرون في الفترتين")), cell_style), Paragraph(cell_(str(lfl["continuing_count"])), cell_style)],
                [Paragraph(cell_(L("صافي المستمرين — الفترة الحالية")), cell_style), Paragraph(cell_(fmt_pounds(lfl["continuing_current_net"])), cell_style)],
                [Paragraph(cell_(L("صافي المستمرين — الفترة السابقة")), cell_style), Paragraph(cell_(fmt_pounds(lfl["continuing_previous_net"])), cell_style)],
                [Paragraph(cell_(L("التغير مثل بمثل")), cell_style), Paragraph(cell_(lfl["continuing_pct"] or "—"), cell_style)],
            ]
            lfl_table = LongTable(lfl_rows, colWidths=[available_width * 0.3, available_width * 0.25], hAlign=halign)
            lfl_table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#FAF3E3")),
            ]))
            story.append(KeepTogether([lfl_heading, lfl_table]))
        if result.warnings:
            story.append(Spacer(1, 2 * mm))
            for warning in result.warnings:
                story.append(Paragraph(cell_(f"{L('تنبيه:')} {_warning_text_ar(warning, language)}"), meta_style))

    for option in sorted(options):
        if option in (10, 11):
            continue
        if option in (8, 9):
            if not first_section:
                story.append(PageBreak())
            first_section = False
            report_type = MONTHLY_OPTION_TYPE[option]
            story.append(Paragraph(cell_(L(MONTHLY_OPTION_LABELS[option])), section_style))
            if report_type in (REPORT_TYPE_PAYROLL, REPORT_TYPE_ATTENDANCE):
                # Writer default / not verified (older note dated 2026-11-23): payroll and attendance sections of
                # the monthly report show approved data only; the note keeps
                # the signed document self-explanatory.
                story.append(Paragraph(cell_(L("يعرض المعتمد فقط")), meta_style))
            series = _monthly_six_month_series(db, month_start, report_type)
            if compare:
                story.append(Paragraph(cell_(L("هذا القسم يعرض اتجاه ستة أشهر؛ لا توجد مقارنة منفصلة بالشهر السابق.")), meta_style))
            if report_type == REPORT_TYPE_ATTENDANCE:
                absence_series = _monthly_six_month_series(db, month_start, "absence")
                story.append(_monthly_chart_drawing_grouped(
                    series, absence_series, "#14495c", "#a33b32",
                    L("الحضور"), L("الغياب"), ltr=language != "ar",
                ))
                story.append(Paragraph(cell_(L("الحضور (الشريط الأزرق): أيام بسجلات حضور معتمدة · الغياب (الشريط الأحمر): أيام غياب محتسبة في مسيرات رواتب معتمدة.")), meta_style))
                story.append(Paragraph(cell_(L("عدد الحضور هو عدد سجلات الموظف/اليوم المعتمدة ذات مدة عمل موجبة، وليس إثبات اكتمال سجل الشهر.")), meta_style))
                if any(v is None for _, v in absence_series):
                    story.append(Paragraph(cell_(L("شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود غياب (فجوة وليست صفرًا).")), meta_style))
            else:
                color = "#8a6d1a"
                story.append(_monthly_chart_drawing(series, color, ltr=language != "ar"))
                if all(value is None for _, value in series):
                    story.append(Paragraph(cell_(L("لا توجد بيانات معتمدة في هذه الفترة بعد.")), meta_style))
                elif any(value is None for _, value in series):
                    story.append(Paragraph(cell_(L("شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود (فجوة وليست صفرًا).")), meta_style))
            continue
        if option == 7 and aggregate_leave:
            if not first_section:
                story.append(PageBreak())
            first_section = False
            story.append(Paragraph(cell_(L(MONTHLY_OPTION_LABELS[7])), section_style))
            story.append(Paragraph(cell_(L("كل حالات الإجازات حسب النوع والحالة — بدون بيانات الموظفين")), meta_style))
            story.append(Paragraph(cell_(L("أيام كل شهر تُعرض في شهرها، وأيام الخصم تُحسب مرة واحدة في شهر بداية الإجازة")), meta_style))
            story.append(Spacer(1, 2 * mm))
            rows = _monthly_leave_aggregate(db, month_start, month_end, all_statuses=True, language=language)
            header = [L("نوع الإجازة"), L("الحالة"), L("عدد الإجازات") if _BL.get() else ("Leave count" if language == "en" else L("عدد الإجازات")), L("إجمالي الأيام"), L("أيام الخصم المسجلة")]
            table_rows = [[Paragraph(cell_(h), header_style) for h in header]]
            for row in rows:
                table_rows.append([
                    Paragraph(cell_(row["leave_type"]), cell_style),
                    Paragraph(cell_(L(LEAVE_STATUS_LABELS[row["status"]])), cell_style),
                    Paragraph(cell_(str(row["count"])), cell_style),
                    Paragraph(cell_(_fmt_count(row["days"])), cell_style),
                    Paragraph(cell_(_fmt_count(row["charged"])), cell_style),
                ])
            if len(table_rows) == 1:
                table_rows.append([Paragraph(cell_(L("لا توجد إجازات في هذا الشهر.")), cell_style)] + [Paragraph("", cell_style)] * 4)
            table = LongTable(table_rows, colWidths=[available_width * 0.28] + [available_width * 0.18] * 4, hAlign=halign)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24415E")),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]))
            story.append(table)
            story.append(Paragraph(cell_(L("المسودة والملغاة معروضتان منفصلتين؛ أيام الخصم المسجلة ليست خصمًا منفذًا من الرصيد.")), meta_style))
            if compare:
                story.append(Paragraph(cell_(L("مقارنة الشهر السابق غير متاحة لهذا القسم أو لا توجد بيانات سابقة قابلة للمقارنة.")), meta_style))
            continue
        if option == 1:
            if not first_section:
                story.append(PageBreak())
            first_section = False
            summary = _payroll_month_summary(db, month_start, month_end)
            story.append(Paragraph(cell_(L(MONTHLY_OPTION_LABELS[1])), section_style))
            story.append(Paragraph(cell_(L("يعرض المعتمد فقط")), meta_style))
            story.append(Paragraph(cell_(f"{L('ملخص إجمالي للشهر — بدون تفاصيل الموظفين')}"), meta_style))
            story.append(Spacer(1, 2 * mm))
            if not summary["current_approved_runs"]:
                story.append(Paragraph(cell_(L("لا توجد مسيرة رواتب معتمدة أو مغلقة لهذا الشهر؛ القيم غير متاحة وليست صفرًا.")), meta_style))
            elif not summary["current_items"]:
                story.append(Paragraph(cell_(L("توجد مسيرة معتمدة أو مغلقة بلا بنود موظفين لهذا الشهر.")), meta_style))
            show_compare = compare and summary["previous"]["employees"] > 0
            header = [L("البند"), L("الشهر الحالي")] + ([L("الشهر السابق"), L("التغير")] if show_compare else [])
            table_rows = [[Paragraph(cell_(h), header_style) for h in header]]
            summary_lines = [
                ("إجمالي الأساسي", "base"),
                ("البدلات والحوافز وبدل الإجازات", "allowances"),
                ("الخصومات والجزاءات", "deductions"),
                ("السلف المخصومة", "advances"),
            ]
            # A carried excess sits outside the net, so its line is printed when the month has one; either way the
            # printed lines read across: base + allowances - deductions - advances + carried + gap = net.
            if summary["current"]["carried"] or (show_compare and summary["previous"]["carried"]):
                summary_lines.append(("مرحَّل إلى الشهر التالي", "carried"))
            summary_lines += [("فرق التقريب", "gap"), ("صافي الرواتب", "net")]
            for label, key in summary_lines:
                row = [Paragraph(cell_(L(label)), cell_style),
                       Paragraph(cell_(f"{fmt_pounds(summary['current'][key])} {L('ج.م')}" if summary["current_approved_runs"] else "—"), cell_style)]
                if show_compare:
                    row.append(Paragraph(cell_(f"{fmt_pounds(summary['previous'][key])} {L('ج.م')}"), cell_style))
                    change = (_gap_pct_change(summary['current'][key], summary['previous'][key]) if key == "gap"
                              else _pct_change(summary['current'][key], summary['previous'][key]))
                    row.append(Paragraph(cell_(str(change or "—") if summary["current_approved_runs"] else "—"), cell_style))
                table_rows.append(row)
            row = [Paragraph(cell_(L("عدد الموظفين")), cell_style),
                   Paragraph(cell_(str(summary["current"]["employees"]) if summary["current_approved_runs"] else "—"), cell_style)]
            if show_compare:
                row.append(Paragraph(cell_(str(summary["previous"]["employees"])), cell_style))
                row.append(Paragraph(cell_(str(_pct_change(Decimal(summary["current"]["employees"]), Decimal(summary["previous"]["employees"])) or "—") if summary["current_approved_runs"] else "—"), cell_style))
            table_rows.append(row)
            col_count = len(header)
            table = LongTable(table_rows, colWidths=[available_width * 0.3] + [available_width * 0.18] * (col_count - 1), hAlign=halign)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24415E")),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]))
            story.append(table)
            if grouped and summary["by_department"]:
                story.append(Spacer(1, 3 * mm))
                story.append(Paragraph(cell_(L("التوزيع حسب القسم — صافي الرواتب")), meta_style))
                dept_rows = [[Paragraph(cell_(L("القسم")), header_style),
                              Paragraph(cell_(L("صافي الرواتب")), header_style),
                              Paragraph(cell_(L("عدد الموظفين")), header_style)]]
                for row in summary["by_department"]:
                    dept_rows.append([
                        Paragraph(cell_(row["department"]), cell_style),
                        Paragraph(cell_(f"{fmt_pounds(row['net'])} {L('ج.م')}"), cell_style),
                        Paragraph(cell_(str(row["employees"])), cell_style),
                    ])
                dept_table = LongTable(dept_rows, colWidths=[available_width * 0.4, available_width * 0.3, available_width * 0.2], hAlign=halign)
                dept_table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24415E")),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#AAB4BE")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]))
                story.append(dept_table)
            if show_compare:
                story.append(Paragraph(cell_(f"{L('الفترة السابقة:')} {summary['period_label']}"), meta_style))
            elif compare:
                story.append(Paragraph(cell_(L("لا توجد مسيرات في الفترة السابقة للمقارنة.")), meta_style))
            continue
        selection = ReportSelection(
            report_type=MONTHLY_OPTION_TYPE[option],
            start_date=month_start,
            end_date=month_end,
            period_choice="custom",
            employee_status="all",  # monthly history is evidence-scoped, not today's active roster
            compare_like_for_like=compare,
            approved_only=MONTHLY_OPTION_TYPE[option] in (REPORT_TYPE_PAYROLL, REPORT_TYPE_ATTENDANCE),
        )
        selection.monthly_calendar_comparison = True
        if option in _MONTHLY_SECTION_FIELDS:
            selection.fields = set(_MONTHLY_SECTION_FIELDS[option])
        else:
            selection.fields = {"emp_name", "emp_code", "emp_department"}
        approved_note = MONTHLY_OPTION_TYPE[option] in (REPORT_TYPE_PAYROLL, REPORT_TYPE_ATTENDANCE)
        extra_note = None
        if MONTHLY_OPTION_TYPE[option] == REPORT_TYPE_LEAVE:
            selection.monthly_leave_clipping = True
            selection.monthly_leave_language = language
            extra_note = "أيام كل شهر تُعرض في شهرها، وأيام الخصم تُحسب مرة واحدة في شهر بداية الإجازة"
        if MONTHLY_OPTION_TYPE[option] == REPORT_TYPE_LEAVE:
            selection.employee_status = "all"  # leave overlap, never today's active-only filter
            for leave_status in ("confirmed", "draft", "cancelled"):
                selection.monthly_leave_status = leave_status
                result = build_report(db, selection, language=language)
                result.title += " · " + LEAVE_STATUS_LABELS[leave_status]
                result.status_label = "كل من له إجازة خلال الفترة مع حالته الحالية"
                render_result(result, extra_note="أيام كل شهر تُعرض في شهرها، وأيام الخصم تُحسب مرة واحدة في شهر بداية الإجازة" + "\n" + "المسودة والملغاة معروضتان منفصلتين؛ أيام الخصم المسجلة ليست خصمًا منفذًا من الرصيد.")
        else:
            result = build_report(db, selection, language=language)
            if selection.report_type == REPORT_TYPE_PAYROLL and not any(group["rows"] for group in result.groups):
                # No current approved item evidence cannot support a zero-cost comparison.
                result.comparison = None
                extra_note = "لا توجد بنود رواتب معتمدة أو مغلقة لهذا الشهر؛ لا تُفترض قيم صفرية للمقارنة."
            if selection.approved_only:
                # This selection deliberately cannot establish unresolved counts.
                result.summary = [(label, value) for label, value in result.summary if label != "أيام غير محسومة"]
                extra_note = "\n".join(filter(None, (extra_note, "هذا القسم يعرض المعتمد فقط ولا يقيس السجلات غير المحسومة.")))
            # Rows are already scoped by each section's actual period evidence.
            # Show current employment status without changing custom columns,
            # approved-only filters, record state, or historical employee data.
            result.columns.insert(
                next((i for i, (key, _, _) in enumerate(result.columns)
                      if not key.startswith("emp_")), len(result.columns)),
                ("employment_status", "حالة الموظف الحالية", False),
            )
            status_by_id = {employee.id: employee.status for employee in _scoped_employees(db, selection)}
            for group in result.groups:
                for row in group["rows"]:
                    row["employment_status"] = {"active": "نشط", "archived": "غادر"}.get(
                        status_by_id.get(row["employee_id"]), "حالة موظف غير معروفة")
            render_result(result, approved_note=approved_note, extra_note=extra_note)

    story.append(Spacer(1, 10 * mm))
    signature_rows = [[
        Paragraph(cell_(L("إعداد: ..............................")), meta_style),
        Paragraph(cell_(L("مراجعة: ..............................")), meta_style),
        Paragraph(cell_(L("اعتماد: ..............................")), meta_style),
    ]]
    signature_table = LongTable(signature_rows, colWidths=[available_width / 3] * 3, hAlign=halign)
    signature_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    story.append(signature_table)

    generated = datetime.now(CAIRO_TZ).strftime("%d/%m/%Y %H:%M")
    footer_text = f"M.Y. Business Hotel{_TITLE_SEP}{_bl_plain([_L_single('استُخرج في:', l) for l in _BL.get()]) if _BL.get() else L('استُخرج في:')} {generated}"
    from app.reports import build_document
    header_text = f"M.Y. Business Hotel{_TITLE_SEP}{_bl_plain([_L_single('التقرير الشهري', l) for l in _BL.get()]) if _BL.get() else L('التقرير الشهري')}{_TITLE_SEP}{month_label_text}"
    build_document(document, story, canvasmaker=_NumberedCanvas.build(font_name, footer_text, language, cell_ if language == "zh" else None,
                                                                     header_text=header_text))
    return output.getvalue()


def build_monthly_xlsx(db: Session, month_start: date, options: set[int], language: str = "ar",
                       aggregate_leave: bool = False) -> bytes:
    """The approved monthly report as an Excel workbook: one sheet per chosen section.

    Sections follow build_monthly_pdf: the same selections, the same approved-only
    scoping, the same notes, the same columns and totals, and the same comparison
    blocks when option 10 is chosen. The six-month sections carry their series as a
    table plus a bar chart instead of the printed chart image.
    """
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill

    unknown = set(options) - MONTHLY_ALL_OPTIONS
    if unknown or not options:
        raise ValueError("خيارات التقرير الشهري غير صالحة.")
    month_start, month_end = monthly_date_bounds(month_start, options)
    _LANG.set(language)  # the department rows and names read it; the monthly builders did not set it before

    def L(text):
        return _L(text, language)

    rtl = language == "ar"
    workbook = Workbook()
    workbook.remove(workbook.active)
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="24415E")
    head_font = Font(bold=True, color="FFFFFF")
    total_fill = PatternFill("solid", fgColor="FDF6E4")
    compare = 10 in options
    grouped = 11 in options
    used_titles: set[str] = set()

    def new_sheet(name):
        title = (name or "Report")[:31]
        base, n = title, 2
        while title in used_titles:
            suffix = f" ({n})"
            title = base[:31 - len(suffix)] + suffix
            n += 1
        used_titles.add(title)
        sheet = workbook.create_sheet(title)
        sheet.sheet_view.rightToLeft = rtl
        return sheet

    def full_width(sheet, row, text=None, columns=8, height=None):
        _full_width_row(sheet, row, columns=columns, height=height)

    def note(sheet, text):
        if text:
            for line in text.splitlines():
                sheet.append([L(line)])
                # The note is one sentence across the sheet, not text inside column A: it was cut mid-phrase on the
                # printed EN, ZH and Arabic pages. Merged across the width it prints whole.
                full_width(sheet, sheet.max_row, L(line))
                sheet.cell(row=sheet.max_row, column=1).font = Font(italic=True, size=9)

    def write_result(name, result, approved_note=False, extra_note=None):
        sheet = new_sheet(name)
        from app.print_layout import HOTEL_NAME
        # The title is translated part by part, like the PDF: L() on the whole composed title left the Arabic
        # section name in the English and Chinese sheets.
        hotel_sep = _XLSX_HOTEL_SEP if rtl else _TITLE_SEP
        sheet.append([f"{HOTEL_NAME}{hotel_sep}" + " · ".join(L(part) for part in result.title.split(" · "))])
        sheet["A1"].font = Font(bold=True, size=13)
        full_width(sheet, 1, sheet["A1"].value)
        sheet.append([f"{L(result.period_label)} · {L(result.scope_label)} · {L(result.status_label)} · "
                      f"{_employee_count_label(result.employee_count, L, language)}"])
        full_width(sheet, sheet.max_row, sheet.cell(row=sheet.max_row, column=1).value)
        if approved_note:
            sheet.append([L("يعرض المعتمد فقط")])
            full_width(sheet, sheet.max_row, sheet.cell(row=sheet.max_row, column=1).value)
        note(sheet, extra_note)
        sheet.append([])
        headers = [L(label) for _, label, _ in result.columns]
        sheet.append(headers)
        header_row = sheet.max_row
        for cell in sheet[sheet.max_row]:
            cell.font = head_font
            cell.fill = head_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        groups = result.groups if grouped else _flatten_groups(result.groups)
        # One merged group prints no group row: the department is already in the subtitle line under the title and
        # in the department column. A report grouped by department keeps its group row, with a spacer row above it
        # so it does not read as part of the header band.
        show_group_rows = len(groups) > 1
        numeric_columns = [index + 1 for index, (_, _, numeric) in enumerate(result.columns) if numeric]

        def whole_pounds(row_number):
            """A figure prints the way the PDF prints it: 7,000, not 7000 (item D)."""
            for column in numeric_columns:
                cell = sheet.cell(row=row_number, column=column)
                if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                    cell.number_format = "#,##0"

        for group in groups:
            if show_group_rows:
                sheet.append([])
                sheet.append([L(group["department"])] + [""] * (len(headers) - 1))
                for cell in sheet[sheet.max_row]:
                    cell.font = bold
                    cell.fill = PatternFill("solid", fgColor="FAF3E3")
            for row in group["rows"]:
                sheet.append([
                    _money_cell(row[key]) if key in MONEY_FIELDS and row.get(key) is not None
                    else (float(row[key]) if isinstance(row.get(key), Decimal) else L(row.get(key, "")))
                    for key, _, _ in result.columns
                ])
                whole_pounds(sheet.max_row)
        if result.totals:
            totals_row = []
            for key, _, numeric in result.columns:
                if numeric and key in result.totals:
                    value = result.totals[key]
                    totals_row.append(_money_cell(value) if key in MONEY_FIELDS and value is not None
                                      else (float(value) if isinstance(value, Decimal) else value))
                elif not any(totals_row):
                    totals_row.append(L(result.totals_label or "الإجمالي"))
                else:
                    totals_row.append("")
            sheet.append(totals_row)
            for cell in sheet[sheet.max_row]:
                cell.font = bold
                cell.fill = total_fill
            whole_pounds(sheet.max_row)
        if result.summary:
            sheet.append([])
            sheet.append([L("الملخص"), ""])
            sheet.cell(row=sheet.max_row, column=1).font = bold
            for label, value in result.summary:
                sheet.append([L(label), L(str(value))])
        if compare:
            if result.comparison and result.comparison.get("items"):
                sheet.append([])
                sheet.append([f"{L('مقارنة بالشهر السابق')} ({result.comparison['period_label']})"])
                sheet.cell(row=sheet.max_row, column=1).font = bold
                sheet.append([L("البند"), L("الشهر الحالي"), L("الشهر السابق"), L("التغير")])
                for cell in sheet[sheet.max_row]:
                    cell.font = head_font
                    cell.fill = head_fill
                for label, current, previous, change, is_money in result.comparison["items"]:
                    sheet.append([L(label),
                                  _money_cell(current) if is_money else (float(current) if isinstance(current, Decimal) else current),
                                  _money_cell(previous) if is_money else (float(previous) if isinstance(previous, Decimal) else previous),
                                  change or "—"])
                    if is_money:
                        sheet.cell(row=sheet.max_row, column=2).number_format = "#,##0"
                        sheet.cell(row=sheet.max_row, column=3).number_format = "#,##0"
                lfl = result.comparison.get("like_for_like")
                if lfl and lfl.get("enabled"):
                    sheet.append([])
                    sheet.append([L("مقارنة مثل بمثل (المستمرون في الفترتين)")])
                    sheet.cell(row=sheet.max_row, column=1).font = bold
                    sheet.append([L("عدد المستمرين"), lfl["continuing_count"]])
                    sheet.append([L("صافي المستمرين — حالية"), float(lfl["continuing_current_net"])])
                    sheet.append([L("صافي المستمرين — سابقة"), float(lfl["continuing_previous_net"])])
                    sheet.append([L("التغير مثل بمثل"), lfl["continuing_pct"] or "—"])
            else:
                sheet.append([])
                sheet.append([L("مقارنة الشهر السابق غير متاحة لهذا القسم أو لا توجد بيانات سابقة قابلة للمقارنة.")])
        if result.warnings:
            sheet.append([])
            for warning in result.warnings:
                sheet.append([f"{L('تنبيه:')} {_warning_text_ar(warning, language)}"])
        for column in range(1, len(headers) + 1):
            letter = sheet.cell(row=header_row, column=column).column_letter
            sheet.column_dimensions[letter].width = 18 if column > 1 else 30
        # The header row is tall enough for the lines each header wraps onto: at the default height the second
        # line of "Basic after proration" printed cut in half (item B). Bold header text in the
        # Arabic and Chinese sheets renders wider than the PDF-calibrated display_width, so the count here is
        # conservative: Arabic and Latin 1.0 per character, CJK 2.0.
        usable = [28.0] + [16.0] * (len(headers) - 1)
        header_lines = max(int(_cell_width(label) // usable[index]) + 1 for index, label in enumerate(headers))
        if header_lines > 1:
            sheet.row_dimensions[header_row].height = header_lines * 14 + 6
        return sheet

    for option in sorted(options):
        if option in (10, 11):
            continue
        if option in (8, 9):
            report_type = MONTHLY_OPTION_TYPE[option]
            sheet = new_sheet(L(MONTHLY_OPTION_LABELS[option]))
            sheet.append([L(MONTHLY_OPTION_LABELS[option])])
            sheet["A1"].font = Font(bold=True, size=13)
            sheet.append([f"{L('الفترة:')} {month_start.strftime('%d/%m/%Y')} {L('إلى')} {month_end.strftime('%d/%m/%Y')}"])
            if report_type in (REPORT_TYPE_PAYROLL, REPORT_TYPE_ATTENDANCE):
                sheet.append([L("يعرض المعتمد فقط")])
            # Notes written into column A alone were cut mid-sentence at that column's edge on the printed pages
            # (p135/p136, p124/p125, p147). Each note is now one merged, wrapped cell with the 30pt
            # its two lines need, and the font sizes and columns are untouched.
            # The merge stops one column short of the chart: the chart object is anchored on column len(headers)+2
            # (E on the attendance chart, D on the payroll chart) and its white body is drawn over that column, so a
            # note merged through it still lost the end of its first line. A:C and A:D print whole; measured on the
            # rendered workbooks in all three languages.
            note_width = 4 if report_type == REPORT_TYPE_ATTENDANCE else 3

            def chart_note(text):
                sheet.append([L(text)])
                full_width(sheet, sheet.max_row, columns=note_width, height=30)

            if compare:
                chart_note("هذا القسم يعرض اتجاه ستة أشهر؛ لا توجد مقارنة منفصلة بالشهر السابق.")
            sheet.append([])
            series = _monthly_six_month_series(db, month_start, report_type)
            absence_series = _monthly_six_month_series(db, month_start, "absence") if report_type == REPORT_TYPE_ATTENDANCE else None
            headers = [L("الشهر"), L("الحضور") if report_type == REPORT_TYPE_ATTENDANCE else L(MONTHLY_OPTION_LABELS[option])]
            if absence_series is not None:
                headers.append(L("الغياب"))
            sheet.append(headers)
            for cell in sheet[sheet.max_row]:
                cell.font = head_font
                cell.fill = head_fill
            first_data_row = sheet.max_row + 1
            money_series = report_type != REPORT_TYPE_ATTENDANCE
            for index, (label, value) in enumerate(series):
                # The chart's own table is money on the payroll series: it printed 5999.6 with a General format
                # while the PDF printed 6000 (reviewer, 9 Dec 2026).
                row = [label, (_money_cell(value) if money_series else value) if value is not None else ""]
                if absence_series is not None:
                    row.append(absence_series[index][1] if absence_series[index][1] is not None else "")
                sheet.append(row)
                if money_series and value is not None:
                    sheet.cell(row=sheet.max_row, column=2).number_format = "#,##0"
            last_data_row = sheet.max_row
            chart = BarChart()
            chart.title = L(MONTHLY_OPTION_LABELS[option])
            chart.add_data(Reference(sheet, min_col=2, min_row=first_data_row - 1, max_row=last_data_row), titles_from_data=True)
            chart.set_categories(Reference(sheet, min_col=1, min_row=first_data_row, max_row=last_data_row))
            if absence_series is not None:
                chart.add_data(Reference(sheet, min_col=3, min_row=first_data_row - 1, max_row=last_data_row), titles_from_data=True)
            sheet.add_chart(chart, sheet.cell(row=first_data_row, column=len(headers) + 2).coordinate)
            if report_type == REPORT_TYPE_ATTENDANCE:
                sheet.append([])
                chart_note("الحضور: أيام بسجلات حضور معتمدة · الغياب: أيام غياب محتسبة في مسيرات رواتب معتمدة.")
                chart_note("عدد الحضور هو عدد سجلات الموظف/اليوم المعتمدة ذات مدة عمل موجبة، وليس إثبات اكتمال سجل الشهر.")
                if any(value is None for _, value in absence_series):
                    chart_note("شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود غياب (فجوة وليست صفرًا).")
            else:
                if all(value is None for _, value in series):
                    chart_note("لا توجد بيانات معتمدة في هذه الفترة بعد.")
                elif any(value is None for _, value in series):
                    chart_note("شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود (فجوة وليست صفرًا).")
            sheet.column_dimensions["A"].width = 28
            continue
        if option == 7 and aggregate_leave:
            sheet = new_sheet(L(MONTHLY_OPTION_LABELS[7]))
            sheet.append([L(MONTHLY_OPTION_LABELS[7])])
            sheet["A1"].font = Font(bold=True, size=13)
            sheet.append([L("كل حالات الإجازات حسب النوع والحالة — بدون بيانات الموظفين")])
            sheet.append([L("أيام كل شهر تُعرض في شهرها، وأيام الخصم تُحسب مرة واحدة في شهر بداية الإجازة")])
            sheet.append([])
            sheet.append([L("نوع الإجازة"), L("الحالة"), L("عدد الإجازات"), L("إجمالي الأيام"), L("أيام الخصم المسجلة")])
            for cell in sheet[sheet.max_row]:
                cell.font = head_font
                cell.fill = head_fill
            rows = _monthly_leave_aggregate(db, month_start, month_end, all_statuses=True, language=language)
            for row in rows:
                sheet.append([row["leave_type"], L(LEAVE_STATUS_LABELS[row["status"]]), row["count"],
                              float(row["days"]), float(row["charged"])])
            if not rows:
                sheet.append([L("لا توجد إجازات في هذا الشهر.")])
            sheet.append([])
            sheet.append([L("المسودة والملغاة معروضتان منفصلتين؛ أيام الخصم المسجلة ليست خصمًا منفذًا من الرصيد.")])
            if compare:
                sheet.append([L("مقارنة الشهر السابق غير متاحة لهذا القسم أو لا توجد بيانات سابقة قابلة للمقارنة.")])
            sheet.column_dimensions["A"].width = 28
            continue
        if option == 1:
            sheet = new_sheet(L(MONTHLY_OPTION_LABELS[1]))
            summary = _payroll_month_summary(db, month_start, month_end)
            sheet.append([L(MONTHLY_OPTION_LABELS[1])])
            sheet["A1"].font = Font(bold=True, size=13)
            full_width(sheet, 1, sheet["A1"].value)
            sheet.append([L("يعرض المعتمد فقط")])
            full_width(sheet, sheet.max_row, sheet.cell(row=sheet.max_row, column=1).value)
            sheet.append([L("ملخص إجمالي للشهر — بدون تفاصيل الموظفين")])
            full_width(sheet, sheet.max_row, sheet.cell(row=sheet.max_row, column=1).value)
            sheet.append([])
            if not summary["current_approved_runs"]:
                sheet.append([L("لا توجد مسيرة رواتب معتمدة أو مغلقة لهذا الشهر؛ القيم غير متاحة وليست صفرًا.")])
            elif not summary["current_items"]:
                sheet.append([L("توجد مسيرة معتمدة أو مغلقة بلا بنود موظفين لهذا الشهر.")])
            show_compare = compare and summary["previous"]["employees"] > 0
            header = [L("البند"), L("الشهر الحالي")] + ([L("الشهر السابق"), L("التغير")] if show_compare else [])
            sheet.append(header)
            for cell in sheet[sheet.max_row]:
                cell.font = head_font
                cell.fill = head_fill
            summary_lines = [
                ("إجمالي الأساسي", "base"),
                ("البدلات والحوافز وبدل الإجازات", "allowances"),
                ("الخصومات والجزاءات", "deductions"),
                ("السلف المخصومة", "advances"),
            ]
            # A carried excess sits outside the net, so its line is printed when the month has one; either way the
            # printed lines read across: base + allowances - deductions - advances + carried + gap = net.
            if summary["current"]["carried"] or (show_compare and summary["previous"]["carried"]):
                summary_lines.append(("مرحَّل إلى الشهر التالي", "carried"))
            summary_lines += [("فرق التقريب", "gap"), ("صافي الرواتب", "net")]
            for label, key in summary_lines:
                row = [L(label), f"{fmt_pounds(summary['current'][key])} {L('ج.م')}" if summary["current_approved_runs"] else "—"]
                if show_compare:
                    row.append(f"{fmt_pounds(summary['previous'][key])} {L('ج.م')}")
                    change = (_gap_pct_change(summary['current'][key], summary['previous'][key]) if key == "gap"
                              else _pct_change(summary['current'][key], summary['previous'][key]))
                    row.append(str(change or "—") if summary["current_approved_runs"] else "—")
                sheet.append(row)
            row = [L("عدد الموظفين"), str(summary["current"]["employees"]) if summary["current_approved_runs"] else "—"]
            if show_compare:
                row.append(str(summary["previous"]["employees"]))
                row.append(str(_pct_change(Decimal(summary["current"]["employees"]), Decimal(summary["previous"]["employees"])) or "—") if summary["current_approved_runs"] else "—")
            sheet.append(row)
            if grouped and summary["by_department"]:
                sheet.append([])
                sheet.append([L("التوزيع حسب القسم — صافي الرواتب")])
                sheet.cell(row=sheet.max_row, column=1).font = bold
                sheet.append([L("القسم"), L("صافي الرواتب"), L("عدد الموظفين")])
                for cell in sheet[sheet.max_row]:
                    cell.font = head_font
                    cell.fill = head_fill
                for dept_row in summary["by_department"]:
                    sheet.append([dept_row["department"], f"{fmt_pounds(dept_row['net'])} {L('ج.م')}", dept_row["employees"]])
            if show_compare:
                sheet.append([f"{L('الفترة السابقة:')} {summary['period_label']}"])
            elif compare:
                sheet.append([L("لا توجد مسيرات في الفترة السابقة للمقارنة.")])
            sheet.column_dimensions["A"].width = 28
            sheet.column_dimensions["B"].width = 20
            continue
        selection = ReportSelection(
            report_type=MONTHLY_OPTION_TYPE[option],
            start_date=month_start,
            end_date=month_end,
            period_choice="custom",
            employee_status="all",
            compare_like_for_like=compare,
            approved_only=MONTHLY_OPTION_TYPE[option] in (REPORT_TYPE_PAYROLL, REPORT_TYPE_ATTENDANCE),
        )
        selection.monthly_calendar_comparison = True
        if option in _MONTHLY_SECTION_FIELDS:
            selection.fields = set(_MONTHLY_SECTION_FIELDS[option])
        else:
            selection.fields = {"emp_name", "emp_code", "emp_department"}
        approved_note = MONTHLY_OPTION_TYPE[option] in (REPORT_TYPE_PAYROLL, REPORT_TYPE_ATTENDANCE)
        extra_note = None
        if MONTHLY_OPTION_TYPE[option] == REPORT_TYPE_LEAVE:
            selection.monthly_leave_clipping = True
            selection.monthly_leave_language = language
            selection.employee_status = "all"
            for leave_status in ("confirmed", "draft", "cancelled"):
                selection.monthly_leave_status = leave_status
                result = build_report(db, selection, language=language)
                # The title printed through L() as one string, so the Arabic status appended here could not be
                # translated and the English and Chinese sheets kept "تقرير الإجازات · مؤكدة".
                result.title += " · " + L(LEAVE_STATUS_LABELS[leave_status])
                result.status_label = "كل من له إجازة خلال الفترة مع حالته الحالية"
                write_result(L(MONTHLY_OPTION_LABELS[option]) + " · " + L(LEAVE_STATUS_LABELS[leave_status]), result,
                             extra_note="أيام كل شهر تُعرض في شهرها، وأيام الخصم تُحسب مرة واحدة في شهر بداية الإجازة\n"
                                        "المسودة والملغاة معروضتان منفصلتين؛ أيام الخصم المسجلة ليست خصمًا منفذًا من الرصيد.")
        else:
            result = build_report(db, selection, language=language)
            if selection.report_type == REPORT_TYPE_PAYROLL and not any(group["rows"] for group in result.groups):
                result.comparison = None
                extra_note = "لا توجد بنود رواتب معتمدة أو مغلقة لهذا الشهر؛ لا تُفترض قيم صفرية للمقارنة."
            if selection.approved_only:
                result.summary = [(label, value) for label, value in result.summary if label != "أيام غير محسومة"]
                extra_note = "\n".join(filter(None, (extra_note, "هذا القسم يعرض المعتمد فقط ولا يقيس السجلات غير المحسومة.")))
            result.columns.insert(
                next((i for i, (key, _, _) in enumerate(result.columns)
                      if not key.startswith("emp_")), len(result.columns)),
                ("employment_status", "حالة الموظف الحالية", False),
            )
            status_by_id = {employee.id: employee.status for employee in _scoped_employees(db, selection)}
            for group in result.groups:
                for row in group["rows"]:
                    row["employment_status"] = {"active": "نشط", "archived": "غادر"}.get(
                        status_by_id.get(row["employee_id"]), "حالة موظف غير معروفة")
            write_result(L(MONTHLY_OPTION_LABELS[option]), result, approved_note=approved_note, extra_note=extra_note)

    from app.print_layout import place_xlsx_logo
    for sheet in workbook.worksheets:
        place_xlsx_logo(sheet, title_row_logo=True, title_rows="1:1")
    # Typed names and departments are text, never formulas (this was the one builder that skipped
    # it, so a name starting with "=" ran as a live formula in the monthly workbook).
    neutralize_formula_cells(workbook)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
