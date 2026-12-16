"""Local Excel reports for HR, attendance, leave, advances, staff actions and payroll."""
import atexit
import logging
from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path

from app.digits import western_digits

from app.print_amounts import printed_pounds
from app.print_layout import TITLE_SEPARATOR as _TITLE_SEP

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.leave_exact_amount import display_exact_text, ledger_amount
from app.payroll_workflow import deduction_line_amount
from app.models import CAIRO_TZ
from app.xlsx_safety import neutralize_formula_cells
from app.models import (
    AdvanceRequest,
    AttendanceDailyRecord,
    Department,
    Employee,
    LeaveBalanceTransaction,
    LeaveRecord,
    LeaveType,
    PayrollItem,
    PayrollPayment,
    PayrollRun,
    StaffAction,
)


def _filtered_date(column, start_date: date, end_date: date):
    return (column >= start_date, column <= end_date)


def _excel_datetime(value):
    """Write a datetime as Cairo wall time; Excel cells carry no timezone.

    The report filters are Cairo-aware, so a UTC value written as-is showed the
    previous day for anything after 22:00 Cairo.
    """
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(CAIRO_TZ).replace(tzinfo=None)
    return value


def _wd(value, western: bool):
    """Digits are 0-9 everywhere except the payroll vocabulary documents, which stay exactly as they were."""
    return western_digits(value) if western else value


_TITLE_BLOCK_ROWS = 3  # title, period, blank: the header row of a titled sheet is row 4


def _write_sheet(workbook: Workbook, title: str, headers: list[str], rows: list[tuple], western: bool = True,
                 title_text: str | None = None, period_text: str | None = None) -> None:
    sheet = workbook.create_sheet(title=title[:31])
    header_row = 1
    if title_text is not None:
        # Titled sheets carry the approved header block: title, period, blank, then the header row
        # (Mo approved the layout, 5 Dec 2026).
        sheet.append([title_text])
        sheet["A1"].font = Font(bold=True, size=14)
        sheet.append([period_text or ""])
        sheet.append([])
        header_row = _TITLE_BLOCK_ROWS + 1
    header_values = [_wd(h, western) for h in headers]
    sheet.append(header_values)
    # Widths and the body style are set per column, not per cell: a year of real
    # data is about a million cells, and one Alignment object on each of them was
    # the whole cost of the export (performance review, 4 Dec 2026).
    widths = [len(str(value or "")) for value in header_values]
    overflows: list[tuple[int, int]] = []
    for row in rows:
        values = [_wd(c, western) for c in row]
        sheet.append(values)
        for index, value in enumerate(values):
            length = len(str(value or ""))
            if index < len(widths) and length > widths[index]:
                widths[index] = length
            # One number format in the printed reports (item O): a bare 6000 reads as a different
            # product from the register's 6,000, hours print as whole numbers, and a half piastre keeps both decimals
            # (item T). This is the same rule the PDF applies through _fmt_number, so the sheet and the page agree.
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                number_format = "#,##0" if float(value).is_integer() else "#,##0.00"
                sheet.cell(row=sheet.max_row, column=index + 1).number_format = number_format
            # A date prints the same way in the workbook and on the page: the sheet showed
            # 2024-03-01 while the PDF of the same sheet showed 01/03/2024.
            elif isinstance(value, datetime):
                sheet.cell(row=sheet.max_row, column=index + 1).number_format = "DD/MM/YYYY HH:MM"
            elif isinstance(value, date):
                sheet.cell(row=sheet.max_row, column=index + 1).number_format = "DD/MM/YYYY"
            if isinstance(value, str) and length > 20:
                # A long name, department, reason or note: it wraps inside its column instead of running over the
                # cell beside it (the name rode over the employee code).
                overflows.append((sheet.max_row, index + 1))
    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{sheet.max_row}"
    from app.print_layout import wrapped_lines
    # A wrapped header needs the height of its lines: a fixed 28 cut the second line of
    # long Arabic headers such as "ملاحظات المراجعة" (render check, 5 Dec 2026).
    header_lines = max(
        wrapped_lines(value, max(4.0, min(max(widths[index] + 3, 12), 46) - 1))
        for index, value in enumerate(header_values)
    )
    sheet.row_dimensions[header_row].height = max(28, header_lines * 14 + 6)
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for cell in sheet[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="24415E")
        cell.alignment = header_alignment
    for index, width in enumerate(widths, start=1):
        column = sheet.column_dimensions[get_column_letter(index)]
        column.width = min(max(width + 3, 12), 46)  # a long full name was cut at 34
    # Excel ignores the alignment set on a column dimension, so a long value ran over the cell beside it (a name over
    # the employee code, 7 Dec 2026). Only the cells that do not fit their column carry the wrap style: a whole
    # sheet of Alignment objects was the cost that made this export slow before.
    if overflows:
        wrapped = Alignment(vertical="top", wrap_text=True)
        for row_index, column_index in overflows:
            sheet.cell(row=row_index, column=column_index).alignment = wrapped


def build_hr_workbook(
    db: Session,
    start_date: date,
    end_date: date,
    employee_id: int | None = None,
    language: str = "en",
) -> bytes:
    if end_date < start_date:
        raise ValueError("End date must not precede start date.")
    # Mo, 6 Dec 2026 22:18 (answer to item 4): the all-modules file is built for the period the
    # user chose, with all of its calculations correct. The payroll sheet keeps the whole payroll month's
    # figures and states that month's own period beside the month, so a partial request never prints a whole
    # month under a partial header. The payroll report itself still refuses a partial month.
    workbook = Workbook()
    workbook.remove(workbook.active)

    from app.i18n import translate_text
    # Names, job titles and departments follow the sheet's language: the all-modules file printed
    # every employee's Arabic name and title in the English and Chinese versions, which breaks the rule that each page
    # is in its own language. The Chinese payslip's Arabic name is a fixed exception and is not this file.
    from app.localized_names import department_name as _local_department
    from app.localized_names import employee_name as _local_name
    from app.localized_names import employee_position as _local_position
    from app.report_builder import _leave_type_label as _local_leave_type

    def name_of(employee) -> str:
        return _local_name(employee, language)

    def position_of(employee) -> str:
        return _local_position(employee, language)

    from app.localized_names import item_employee_name as _item_name

    def _local_item_name(item) -> str:
        return _item_name(item, language)

    def department_of(employee) -> str:
        return _local_department(employee.department, language) if employee.department else ""

    def word(arabic: str) -> str:
        """An approved Arabic label in the chosen language (the catalog holds English and Chinese)."""
        return arabic if language == "ar" else translate_text(arabic, language)

    def sheet_label(name: str) -> str:
        """The sheet label the tree already used (legacy map): no translation changes without Mo."""
        return name if language == "en" else _legacy_L(name, language)

    comprehensive = word("شامل")
    period_text = (f"{word('الفترة:')} {start_date.strftime('%d/%m/%Y')} "
                   f"{word('إلى')} {end_date.strftime('%d/%m/%Y')}")

    def sheet(name: str, headers: list[str], rows: list[tuple], western: bool = True) -> None:
        """One titled sheet: sheet label + شامل on row 1, the period on row 2, the header on row 4."""
        from app.print_layout import HOTEL_NAME
        _write_sheet(workbook, name, headers, rows, western,
                     title_text=f"{HOTEL_NAME} — {sheet_label(name)} · {comprehensive}", period_text=period_text)

    employee_query = select(Employee).order_by(Employee.code)
    if employee_id is not None:
        employee_query = employee_query.where(Employee.id == employee_id)
    employees = db.scalars(employee_query).all()
    if employee_id is not None and not employees:
        raise ValueError("Selected employee was not found.")
    sheet(
        "Employees",
        ["Employee code", "Full name", "Department", "Position", "Hire date", "Status", "Basic salary", "Daily hours", "Phone"],
        [
            (
                employee.code,
                name_of(employee),
                department_of(employee),
                position_of(employee),
                employee.hire_date,
                employee.status,
                float(employee.basic_salary),
                float(employee.daily_hours),
                employee.phone or "",
            )
            for employee in employees
        ],
    )

    attendance = db.scalars(
        select(AttendanceDailyRecord)
        .where(*_filtered_date(AttendanceDailyRecord.work_date, start_date, end_date))
        .where(AttendanceDailyRecord.employee_id == employee_id if employee_id is not None else True)
        .order_by(AttendanceDailyRecord.work_date, AttendanceDailyRecord.employee_id)
    ).all()
    employee_map = {employee.id: employee for employee in employees}
    sheet(
        "Attendance",
        ["Work date", "Employee code", "Employee", "Status", "Scheduled in", "Scheduled out", "Approved in", "Approved out", "Worked minutes", "Review notes"],
        [
            (
                record.work_date,
                employee_map[record.employee_id].code if record.employee_id in employee_map else "",
                name_of(employee_map[record.employee_id]) if record.employee_id in employee_map else "",
                record.status,
                record.scheduled_start_at,
                record.scheduled_end_at,
                record.approved_clock_in,
                record.approved_clock_out,
                record.worked_minutes,
                record.review_notes or "",
            )
            for record in attendance
        ],
    )

    leave_records = db.scalars(
        select(LeaveRecord)
        .where(LeaveRecord.start_date <= end_date, LeaveRecord.end_date >= start_date)
        .where(LeaveRecord.employee_id == employee_id if employee_id is not None else True)
        .order_by(LeaveRecord.start_date, LeaveRecord.employee_id)
    ).all()
    leave_types = {
        item.id: _local_leave_type(item, language)
        for item in db.scalars(select(LeaveType)).all()
    }
    sheet(
        "Leave",
        ["Employee code", "Employee", "Leave type", "Start", "End", "Calendar days", "Charged days", "Status",
         "Retroactive for month", "Reason"],
        [
            (
                employee_map[item.employee_id].code if item.employee_id in employee_map else "",
                name_of(employee_map[item.employee_id]) if item.employee_id in employee_map else "",
                leave_types.get(item.leave_type_id, ""),
                item.start_date,
                item.end_date,
                item.calendar_days,
                float(item.charged_days),
                item.status,
                # An entry moved into the open month says which month it was really about, so the report never reads as
                # a leave that happened in a month it did not (16 Dec 2026).
                item.retroactive_for_month.strftime("%Y-%m") if item.retroactive_for_month else "",
                item.reason,
            )
            for item in leave_records
        ],
    )

    balance_transactions = db.scalars(
        select(LeaveBalanceTransaction)
        .where(LeaveBalanceTransaction.created_at >= datetime.combine(start_date, time.min, tzinfo=CAIRO_TZ), LeaveBalanceTransaction.created_at < datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=CAIRO_TZ))
        .where(LeaveBalanceTransaction.employee_id == employee_id if employee_id is not None else True)
        .order_by(LeaveBalanceTransaction.created_at, LeaveBalanceTransaction.id)
    ).all()
    sheet(
        "Leave balances",
        ["Date", "Employee code", "Employee", "Leave type ID", "Transaction", "Days delta", "Reason", "Recorded by"],
        [
            (
                _excel_datetime(item.created_at),
                employee_map[item.employee_id].code if item.employee_id in employee_map else "",
                name_of(employee_map[item.employee_id]) if item.employee_id in employee_map else "",
                item.leave_type_id,
                _legacy_transaction_type(item.transaction_type, language),
                display_exact_text(ledger_amount(item)),
                item.reason,
                item.created_by,
            )
            for item in balance_transactions
        ],
    )

    actions = db.scalars(
        select(StaffAction)
        .where(StaffAction.created_at >= datetime.combine(start_date, time.min, tzinfo=CAIRO_TZ), StaffAction.created_at < datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=CAIRO_TZ))
        .where(StaffAction.employee_id == employee_id if employee_id is not None else True)
        .order_by(StaffAction.created_at, StaffAction.id)
    ).all()
    sheet(
        "Sanctions rewards",
        ["Date", "Employee code", "Employee", "Type", "Category", "Title", "Financial", "Amount", "Payroll month", "Status", "Reason"],
        [
            (
                _excel_datetime(item.created_at),
                employee_map[item.employee_id].code if item.employee_id in employee_map else "",
                name_of(employee_map[item.employee_id]) if item.employee_id in employee_map else "",
                item.kind,
                item.category,
                item.title,
                item.is_financial,
                float(item.amount) if item.amount is not None else None,
                item.payroll_month,
                item.status,
                item.reason,
            )
            for item in actions
        ],
    )

    advances = db.scalars(
        select(AdvanceRequest)
        .where(*_filtered_date(AdvanceRequest.request_date, start_date, end_date))
        .where(AdvanceRequest.employee_id == employee_id if employee_id is not None else True)
        .order_by(AdvanceRequest.request_date, AdvanceRequest.employee_id)
    ).all()
    sheet(
        "Advances",
        ["Request date", "Employee code", "Employee", "Payroll month", "Amount", "Salary basis", "Status", "Paid at", "Deducted at", "Reason"],
        [
            (
                item.request_date,
                employee_map[item.employee_id].code if item.employee_id in employee_map else "",
                name_of(employee_map[item.employee_id]) if item.employee_id in employee_map else "",
                item.payroll_month,
                float(item.amount),
                float(item.salary_basis),
                item.status,
                _excel_datetime(item.paid_at),
                _excel_datetime(item.deducted_at),
                item.reason,
            )
            for item in advances
        ],
    )

    payroll_rows = db.execute(
        select(PayrollRun, PayrollItem, Employee)
        .join(PayrollItem, PayrollItem.payroll_run_id == PayrollRun.id)
        .join(Employee, Employee.id == PayrollItem.employee_id)
        .where(PayrollRun.period_start <= end_date, PayrollRun.period_end >= start_date)
        .where(PayrollItem.employee_id == employee_id if employee_id is not None else True)
        .order_by(PayrollRun.period_start, Employee.code)
    ).all()
    payment_sums = dict(
        db.execute(
            select(PayrollPayment.payroll_item_id, func.coalesce(func.sum(PayrollPayment.amount), 0))
            # Superseded payments were corrected away; only active records count,
            # matching payment_totals() everywhere else.
            .where(PayrollPayment.superseded_by_payment_id.is_(None))
            .group_by(PayrollPayment.payroll_item_id)
        ).all()
    )
    from app.allowance_catalog import total as allowance_total

    def money(value):
        """A money cell holds the pounds it prints (Mo, WhatsApp 6 Dec 2026 22:17–22:19).

        The sheet wrote the exact piastre figures beside a net that was already whole, so a row's components did not add
        up to the net printed on the same row (reviewer, 9 Dec 2026, REP-1). Only the printed figure changes; the stored
        amounts are untouched.
        """
        return float(printed_pounds(value))

    sheet(
        "Payroll",
        ["Month", "Period", "Pay date", "Run status", "Employee code", "Employee", "Basic", "Base after proration", "Attendance bonus", "Performance bonus", "Occupancy bonus", "Overtime", "Other bonus", "Allowances", "Absence deduction", "Lateness deduction", "Insurance", "Taxes", "Other deductions", "Advance", "Financial reward", "Financial sanction", "Leave cash payout", "Carried in deduction", "Carried out (unabsorbed)", "Net pay", "Paid", "Remaining"],
        [
            (
                run.period_start,
                f"{run.period_start.strftime('%d/%m/%Y')} {word('إلى')} {run.period_end.strftime('%d/%m/%Y')}",
                run.pay_date,
                run.status,
                item.employee_code_snapshot,
                _local_item_name(item),
                money(item.salary_basis),
                money(item.base_salary),
                money(item.attendance_bonus),
                money(item.performance_bonus),
                money(item.occupancy_bonus),
                money(item.overtime_amount),
                money(item.other_bonus),
                money(allowance_total(item)),
                money(deduction_line_amount(item, "absence_deduction")),
                money(deduction_line_amount(item, "lateness_deduction")),
                money(deduction_line_amount(item, "insurance_share")),
                money(deduction_line_amount(item, "taxes")),
                money(deduction_line_amount(item, "other_deductions")),
                money(deduction_line_amount(item, "advance_deduction")),
                money(item.staff_reward_amount),
                money(deduction_line_amount(item, "staff_sanction_amount")),
                money(item.leave_cash_amount),
                money(deduction_line_amount(item, "carried_in_deduction")),
                money(item.carried_out_amount),
                money(item.net_pay),
                money(payment_sums.get(item.id, 0)),
                money(max(0, item.net_pay - payment_sums.get(item.id, 0))),
            )
            for run, item, employee in payroll_rows
        ],
    )

    from types import SimpleNamespace as _NS

    def _Dept(name, name_en):
        return _NS(name=name, name_en=name_en)

    department_rows = db.execute(
        select(
            Department.name,
            Department.name_en,
            func.count(Employee.id),
            func.coalesce(func.sum(Employee.basic_salary), 0),
        )
        .outerjoin(Employee, and_(Employee.department_id == Department.id, Employee.status == "active"))
        .group_by(Department.id, Department.name, Department.name_en)
        .order_by(Department.name)
    ).all()
    sheet(
        "Departments",
        ["Department", "Employee count", "Current monthly basic payroll"],
        [(_local_department(_Dept(name, name_en), language), count, float(total))
         for name, name_en, count, total in department_rows],
    )

    for sheet in workbook.worksheets:
        # Which columns hold a stored code is read from the AUTHORED headers, before they are translated: the names in
        # _ENUM_COLUMNS are English, so reading them after the pass found nothing in the Arabic and Chinese files and
        # the payroll run status printed `closed` / `approved` / `draft` raw beside translated headers (Claude/ChatGPT
        # print review, 11 Dec 2026).
        enum_columns = {index for index, header in enumerate(sheet[_TITLE_BLOCK_ROWS + 1], start=1)
                        if isinstance(header.value, str) and header.value in _ENUM_COLUMNS}
        if language != "en":
            sheet.title = _legacy_L(sheet.title, language)[:31]
            sheet.sheet_view.rightToLeft = language == "ar"
            for header_cell in sheet[_TITLE_BLOCK_ROWS + 1]:
                if isinstance(header_cell.value, str):
                    header_cell.value = _legacy_L(header_cell.value, language)
        # The period line is one line: the column's body style wraps, and a wrapped line
        # was clipped to "الفترة:" in print (render check, 5 Dec 2026).
        sheet.cell(row=2, column=1).alignment = Alignment(
            horizontal="right" if language == "ar" else "left", vertical="center")
        # Only a column that holds a stored status or type code is translated. The pass used to run on every string
        # cell, so a note or a name that happened to read "closed" came out as the translated status word (reviewer,
        # 9 Dec 2026, REP-3).
        for data_row in sheet.iter_rows(min_row=_TITLE_BLOCK_ROWS + 2):
            for data_cell in data_row:
                if data_cell.column in enum_columns and isinstance(data_cell.value, str):
                    data_cell.value = _legacy_enum(data_cell.value, language)

    # Every sheet carries the title block, so the transparent logo sits in A1 beside the sheet
    # label and rows 1:4 repeat on each printed page (Mo approved, 5 Dec 2026).
    from app.print_layout import place_xlsx_logo
    for sheet in workbook.worksheets:
        place_xlsx_logo(sheet, title_row_logo=True, title_rows="1:4")

    neutralize_formula_cells(workbook)  # after every value rewrite above: typed text never runs as a formula
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def validate_workbook(data: bytes) -> list[str]:
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        return workbook.sheetnames
    finally:
        workbook.close()



def _pdf_cjk_font_name() -> str:
    """Chinese PDF font: the bundled TrueType font, embedded (subset) in every PDF, so the page reads the same in any viewer.
    It has no Latin letters or digits: use _pdf_cell_cjk so those runs use the Latin-capable font."""
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    font_name = "MYHotelCJK"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(Path(__file__).parent / "static/fonts/DroidSansFallbackFull.ttf")))
    return font_name


_CJK_RUN = r"([\u3000-\u303f\u3400-\u9fff\uff00-\uffef]+)"


BL_SEP = " \u2063\u00b7 "  # joins the two languages of a bilingual title/header; the invisible mark lets the PDF cells order the halves


def bl_resolve(text: str, sep: str = BL_SEP) -> str:
    """Turn marked bilingual groups into two full lines (one per language) joined by the separator; plain text is unchanged."""
    import re as _re
    if "\ue000" not in text:
        return text
    pattern = _re.compile("\ue000(.*?)\ue002", _re.S)
    groups = pattern.findall(text)
    if len(groups) == 1 and not any(ch.isalpha() for ch in pattern.sub("", text)):
        # numbers around a single bilingual word (an amount and its currency): the number shows once
        halves = groups[0].split("\ue001")
        if halves[0] == halves[-1]:
            return pattern.sub(lambda m: halves[0], text)
        return pattern.sub(lambda m: halves[0] + sep + halves[-1], text)
    first = pattern.sub(lambda m: m.group(1).split("\ue001")[0], text)
    second = pattern.sub(lambda m: m.group(1).split("\ue001")[-1], text)
    return first if first == second else first + sep + second


def _bl_segments(text: str, render) -> str | None:
    """Render each language half on its own, then place them in reading order (Arabic half on the right)."""
    text = bl_resolve(text)
    if BL_SEP not in text:
        return None
    halves = text.split(BL_SEP)
    # CJK text has no spaces to wrap at: break long Chinese halves after their commas so a narrow header cell shows all of it
    halves = [h.replace("，", "，\n") if len(h) > 14 and any("\u4e00" <= c <= "\u9fff" for c in h) else h for h in halves]
    shown = [render(h) for h in halves]
    if any(_has_arabic(h) for h in halves):
        shown.reverse()
    return " \u00b7 ".join(shown)


def _pdf_cell_cjk(value, latin_font: str, western: bool = True) -> str:
    """PDF cell for Chinese documents: Chinese runs in the CJK font, everything else (digits, Latin, Arabic) in latin_font."""
    import re as _re
    from xml.sax.saxutils import escape
    text = _wd("" if value is None else str(value), western)
    joined = _bl_segments(text, lambda h: _pdf_cell_cjk(h, latin_font, western))
    if joined is not None:
        return joined.replace(" \u00b7 ", f' <font name="{latin_font}">\u00b7</font> ')
    text = bl_resolve(text)
    out = []
    for part in _re.split(_CJK_RUN, text):
        if not part:
            continue
        if _re.fullmatch(_CJK_RUN, part):
            out.append(escape(part).replace("\n", "<br/>"))
        else:
            out.append(f'<font name="{latin_font}">{_pdf_cell(part, western=western)}</font>')
    return "".join(out)


def _pdf_cell_mixed(value, arabic_font: str, western: bool = True) -> str:
    """PDF cell for CJK documents: Arabic data runs use the Arabic font inside the CJK one."""
    import re as _re
    from xml.sax.saxutils import escape
    text = _wd("" if value is None else str(value), western)
    joined = _bl_segments(text, lambda h: _pdf_cell_mixed(h, arabic_font, western))
    if joined is not None:
        return joined.replace(" \u00b7 ", f' <font name="{arabic_font}">\u00b7</font> ')
    text = bl_resolve(text)
    if not any("\u0600" <= char <= "\u06ff" for char in text):
        return escape(text).replace("\n", "<br/>")
    parts = _re.split(r"([\u0600-\u06ff][\u0600-\u06ff\s،؛.-]*)", text)
    rendered = []
    for part in parts:
        if part and any("\u0600" <= c <= "\u06ff" for c in part):
            rendered.append(f'<font name="{arabic_font}">{_pdf_cell(part, western=western)}</font>')
        elif part:
            rendered.append(escape(part))
    return "".join(rendered)


_LEGACY_LABELS = {
    "Employees": ("الموظفون", "员工"),
    "Attendance": ("الحضور", "考勤"),
    "Leave": ("الإجازات", "请假"),
    "Leave balances": ("أرصدة الإجازات", "休假余额"),
    # The same wording the leave screen prints, so the report and the screen say one thing (16 Dec 2026).
    "Retroactive for month": ("بأثر رجعي عن شهر", "追溯至月份"),
    "Sanctions rewards": ("الجزاءات والمكافآت", "奖惩"),
    "Advances": ("السلف", "预支款"),
    "Payroll": ("الرواتب", "工资"),
    "Departments": ("الأقسام", "部门"),
    "Employee code": ("رقم الموظف", "员工编号"),
    "Full name": ("الاسم الكامل", "全名"),
    "Department": ("القسم", "部门"),
    "Position": ("المسمى الوظيفي", "职位"),
    "Hire date": ("تاريخ التعيين", "入职日期"),
    "Status": ("الحالة", "状态"),
    "Basic salary": ("الراتب الأساسي", "基本工资"),
    "Daily hours": ("ساعات العمل اليومية", "每日工时"),
    "Phone": ("الهاتف", "电话"),
    "Work date": ("تاريخ العمل", "工作日期"),
    "Employee": ("الموظف", "员工"),
    "Scheduled in": ("الحضور المجدول", "应到时间"),
    "Scheduled out": ("الانصراف المجدول", "应离时间"),
    "Approved in": ("الحضور المعتمد", "实到时间"),
    "Approved out": ("الانصراف المعتمد", "实离时间"),
    "Worked minutes": ("دقائق العمل", "工作分钟数"),
    "Review notes": ("ملاحظات المراجعة", "审核备注"),
    "Leave type": ("نوع الإجازة", "请假类型"),
    "Start": ("البداية", "开始"),
    "End": ("النهاية", "结束"),
    "Calendar days": ("أيام التقويم", "日历天数"),
    "Charged days": ("الأيام المحتسبة", "计扣天数"),
    "Reason": ("السبب", "原因"),
    "Date": ("التاريخ", "日期"),
    "Leave type ID": ("رقم نوع الإجازة", "请假类型编号"),
    "Transaction": ("الحركة", "交易"),
    "Days delta": ("تغير الأيام", "天数变动"),
    "Recorded by": ("سُجل بواسطة", "记录人"),
    "Type": ("النوع", "类型"),
    "Category": ("التصنيف", "类别"),
    "Title": ("العنوان", "标题"),
    "Financial": ("مالي", "是否涉款"),
    "Amount": ("المبلغ", "金额"),
    "Payroll month": ("شهر الراتب", "工资月份"),
    "Request date": ("تاريخ الطلب", "申请日期"),
    "Salary basis": ("أساس الاحتساب", "计算基数"),
    "Paid at": ("وقت الصرف", "发放时间"),
    "Deducted at": ("وقت الخصم", "扣款时间"),
    "Month": ("الشهر", "月份"),
    "Period": ("الفترة", "期间"),
    "Pay date": ("تاريخ الصرف", "发放日期"),
    # «Allowances» was the one Payroll header with no entry here, so the Arabic and Chinese exports carried the English
    # word in the middle of 27 translated ones (Claude/ChatGPT print review, 11 Dec 2026).
    "Allowances": ("البدلات", "津贴"),
    "Run status": ("حالة المسير", "工资批次状态"),
    "Basic": ("الأساسي", "基本工资"),
    "Base after proration": ("الأساسي بعد التناسب", "按比例折算后基本工资"),
    "Attendance bonus": ("بدل حضور", "出勤津贴"),
    "Performance bonus": ("بدل أداء", "绩效津贴"),
    "Occupancy bonus": ("بدل إشغال", "入住率津贴"),
    "Overtime": ("الوقت الإضافي", "加班"),
    "Other bonus": ("بدلات أخرى", "其他奖金"),
    "Absence deduction": ("خصم غياب", "缺勤扣款"),
    "Lateness deduction": ("خصم تأخير", "迟到扣款"),
    "Insurance": ("تأمينات", "社保"),
    "Taxes": ("ضرائب", "税费"),
    "Other deductions": ("خصومات أخرى", "其他扣款"),
    "Advance": ("خصم السلفة", "预支扣款"),
    "Financial reward": ("مكافأة مالية", "奖金"),
    "Financial sanction": ("جزاء مالي", "罚款"),
    "Leave cash payout": ("بدل رصيد الإجازات", "休假余额兑现"),
    "Carried in deduction": ("مرحّل من الشهر السابق", "上月结转扣款"),
    "Carried to next month": ("مرحَّل إلى الشهر التالي", "结转至下月"),
    "Carried out (unabsorbed)": ("خصم مرحّل للشهر القادم", "结转至下月"),
    "Net pay": ("صافي الراتب", "实发工资"),
    "Paid": ("المصروف", "已发放"),
    "Remaining": ("المتبقي", "剩余"),
    "Employee count": ("عدد الموظفين", "员工数"),
    "Current monthly basic payroll": ("إجمالي الرواتب الأساسية الشهرية الحالية", "当前月基本工资总额"),
}


# Internal status/type codes stored in the database. Exports translate the
# display value only; stored values are never changed.
_LEGACY_ENUMS = {
    "active": ("نشط", "Active", "在职"),
    "archived": ("مؤرشف", "Archived", "已存档"),
    "draft": ("مسودة", "Draft", "草稿"),
    "approved": ("معتمد", "Approved", "已批准"),
    "pending": ("معلق", "Pending", "待处理"),
    "rejected": ("مرفوض", "Rejected", "已拒绝"),
    "cancelled": ("ملغي", "Cancelled", "已取消"),
    "closed": ("مغلق", "Closed", "已关闭"),
    "reopened": ("معاد فتحه", "Reopened", "已重新打开"),
    "under_review": ("قيد المراجعة", "Under Review", "审核中"),
    "needs_review": ("يحتاج مراجعة", "Needs Review", "需要审核"),
    "ready_for_review": ("جاهز للمراجعة", "Ready for Review", "待审核"),
    "success": ("ناجح", "Successful", "成功"),
    "failed": ("فاشل", "Failed", "失败"),
    "regular": ("عادية", "Regular", "普通"),
    "installment": ("مقسطة", "Installment", "分期"),
    "sanction": ("جزاء", "Sanction", "处罚"),
    "reward": ("مكافأة", "Reward", "奖励"),
    "viewed": ("تم الاطلاع", "Viewed", "已告知"),
    "declined": ("مرفوض", "Declined", "拒绝确认"),
    "unpaid": ("غير مدفوع", "Unpaid", "未支付"),
    "partially_paid": ("مدفوع جزئيًا", "Partially Paid", "部分支付"),
    "paid": ("مدفوع", "Paid", "已支付"),
    "deducted": ("مخصومة", "Deducted", "已扣除"),
    "confirmed": ("مؤكدة", "Confirmed", "已确认"),
    "scheduled": ("مجدول", "Scheduled", "已排班"),
    "imported": ("مستورد", "Imported", "已导入"),
    "uploaded": ("مرفوع", "Uploaded", "已上传"),
    "applied": ("مطبَّق", "Applied", "已应用"),
    "present": ("حاضر", "Present", "出勤"),
    "absent": ("غائب", "Absent", "缺勤"),
}
_LEGACY_ENUM_INDEX = {"ar": 0, "en": 1, "zh": 2}
# The headers whose cells hold one of those stored codes. Nothing else is translated by the export pass.
_ENUM_COLUMNS = {"Status", "Run status", "Type"}
# The columns that carry money, in the authored English headers the sheets are built with. A number in any other
# column is a count, a number of days or a number of years and prints without thousands separators (REP-2).
_MONEY_HEADERS = {
    "Basic", "Base after proration", "Attendance bonus", "Performance bonus", "Occupancy bonus", "Overtime",
    "Other bonus", "Allowances", "Absence deduction", "Lateness deduction", "Insurance", "Taxes",
    "Other deductions", "Advance", "Financial reward", "Financial sanction", "Leave cash payout",
    "Carried in deduction", "Carried out (unabsorbed)", "Net pay", "Paid", "Remaining", "Amount", "Salary basis",
    "Basic salary", "Current monthly basic payroll",
}

# Leave ledger movement codes, in the three report languages. "opening" and "adjustment" reuse the
# catalog's approved wording (i18n: "رصيد افتتاحي" / "Opening balance" / "期初余额", "تسوية" /
# "Adjustment" / "调整"). The two leave rows are new wording chosen under Mo's delegation
# (5 Dec 2026) and belong in the list of new wordings sent to him for approval.
_LEGACY_TRANSACTION_TYPES = {
    "opening": ("رصيد افتتاحي", "Opening balance", "期初余额"),
    "adjustment": ("تسوية", "Adjustment", "调整"),
    "leave_use": ("خصم إجازة", "Leave used", "休假扣减"),
    "leave_reversal": ("إرجاع إجازة", "Leave reversal", "休假冲回"),
}


def _legacy_enum(value: str, language: str) -> str:
    """Translate a stored status/type code for display; anything else passes through."""
    translations = _LEGACY_ENUMS.get(value)
    if translations is None:
        return value
    return translations[_LEGACY_ENUM_INDEX.get(language, 1)]


def _legacy_transaction_type(value: str, language: str) -> str:
    """Translate a leave ledger movement code for display; an unknown code passes through."""
    translations = _LEGACY_TRANSACTION_TYPES.get(value)
    if translations is None:
        return value
    return translations[_LEGACY_ENUM_INDEX.get(language, 1)]


def _legacy_L(text: str, language: str) -> str:
    """Translate a legacy export label (authored in English) to ar/zh; en stays as authored."""
    if language == "en" or not isinstance(text, str):
        return text
    pair = _LEGACY_LABELS.get(text)
    if pair is None:
        return text
    return pair[0] if language == "ar" else pair[1]


# IBM Plex Sans Arabic, static Regular and Bold, shipped exactly as published: OFL 1.1 carries a Reserved Font Name
# ("Plex"), so the files travel unmodified and under their own name, with the licence beside them. Chosen by the
# owner on 15 Dec 2026 over Amiri, whose naskh calligraphy read as a book rather than as a payroll document.
BUNDLED_ARABIC_FONT = Path(__file__).resolve().parent / "static" / "fonts" / "IBMPlexSansArabic-Regular.ttf"
BUNDLED_ARABIC_BOLD_FONT = Path(__file__).resolve().parent / "static" / "fonts" / "IBMPlexSansArabic-Bold.ttf"
BUNDLED_ARABIC_FONT_NAME = "MYHotelArabicBundled"

# Two lines per run at most, not one per font lookup: a single document asks for the font several times (a payslip asks
# five), and a print run of twelve documents wrote twenty-one lines, which reads as noise rather than as a machine to
# check. The first fallback says so at once, with the path, because the laptop may be closed or the process killed
# before it exits; the count of documents follows in one line when the program exits.
_FALLBACK = {"documents": 0, "hit": False, "path": "", "announced": False}


def note_document_start() -> None:
    """Close the previous printed document for the fallback count. Every document builder calls this once.

    Calling it more often than once per document is harmless: it only counts a document that had a fallback lookup.
    """
    if _FALLBACK["hit"]:
        _FALLBACK["documents"] += 1
        _FALLBACK["hit"] = False


def report_font_fallback() -> None:
    """Write the count line for this run, then forget it so a second call cannot repeat it.

    Called from the application's shutdown: uvicorn stops on SIGTERM, closes cleanly and re-raises the signal, so the
    process ends with 143 and atexit handlers never run (measured 15 Dec 2026). The atexit registration below stays for
    the processes that are not a server - a script that prints one document - and this function forgets the count, so
    a run that reaches both writes the line once.
    """
    note_document_start()
    if _FALLBACK["documents"]:
        logging.getLogger(__name__).warning(
            "the bundled Arabic font is missing at %s: %d document(s) printed with a device font instead, so a name "
            "carrying a ligature (U+FDF2, «الله») can print as a box where that font has no glyph for it",
            _FALLBACK["path"], _FALLBACK["documents"])
        _FALLBACK["documents"] = 0
        _FALLBACK["path"] = ""
    _FALLBACK["announced"] = False


atexit.register(report_font_fallback)


def _pdf_font_name() -> str:
    """The font Arabic is drawn with: the one bundled with the program first, then a device font.

    The shaper emits Arabic presentation forms - U+FDF2 for «الله», U+FEFB and U+FEFC for lam-alef - and a device font
    may not carry them. DejaVuSans has the letters and the lam-alef forms but no U+FDF2, so a name reading «طارق عبد
    الله» printed «طارق عبد □» on the register, the payslip and the employee card (14 Dec 2026). The bundled font
    carries the whole block, so the three documents print the same on the hotel laptop and on any other machine. The
    device list stays as the fallback, and a missing bundled font says so in the log instead of failing the print: the
    hotel's own log then shows which machine fell back.
    """
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if BUNDLED_ARABIC_FONT.is_file():
        if BUNDLED_ARABIC_FONT_NAME not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(BUNDLED_ARABIC_FONT_NAME, str(BUNDLED_ARABIC_FONT)))
            # The bold file is the real Bold 700, not a synthesized stroke: a bold heading drawn by thickening the regular
            # distorts the Arabic joins, and the two static files are what the owner asked to ship (15 Dec 2026).
            if BUNDLED_ARABIC_BOLD_FONT.is_file():
                pdfmetrics.registerFont(TTFont(BUNDLED_ARABIC_FONT_NAME + "-Bold", str(BUNDLED_ARABIC_BOLD_FONT)))
                pdfmetrics.registerFontFamily(BUNDLED_ARABIC_FONT_NAME, normal=BUNDLED_ARABIC_FONT_NAME,
                                              bold=BUNDLED_ARABIC_FONT_NAME + "-Bold",
                                              italic=BUNDLED_ARABIC_FONT_NAME,
                                              boldItalic=BUNDLED_ARABIC_FONT_NAME + "-Bold")
        return BUNDLED_ARABIC_FONT_NAME
    _FALLBACK["hit"] = True
    _FALLBACK["path"] = str(BUNDLED_ARABIC_FONT)
    if not _FALLBACK["announced"]:
        _FALLBACK["announced"] = True
        logging.getLogger(__name__).warning(
            "the bundled Arabic font is missing at %s: printing with a device font instead, so a name carrying a "
            "ligature (U+FDF2, «الله») can print as a box where that font has no glyph for it", BUNDLED_ARABIC_FONT)
    candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/tahoma.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
    ]
    for font_path in candidates:
        if font_path.is_file():
            font_name = "MYHotelArabic"
            if font_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
            return font_name
    raise RuntimeError("An Arabic-capable system font is required to create the PDF report.")


_ARABIC_RESHAPER = None


def _arabic_reshaper():
    """One shared reshaper: building it per cell re-parsed its configuration thousands of times per report."""
    global _ARABIC_RESHAPER
    if _ARABIC_RESHAPER is None:
        import arabic_reshaper
        # Ligatures stay on, the package default the module-level `reshape` call used before this cache existed.
        # `support_ligatures: False` arrived inside the 22 Nov 2026 reports-redesign commit (32622fd7), whose message
        # is about the report screens and says nothing about shaping, and nothing in the repository records a reason
        # for it. With ligatures off the shaper emits the two contextual forms instead of the lam+alef ligature and
        # ReportLab draws them apart, so every Arabic PDF printed «ل ا غير» (found in the 11 Dec 2026 review). This is the only
        # shaper for the PDF paths: `_pdf_cell` here and `_visual` in app/form_layout.py both use it.
        _ARABIC_RESHAPER = arabic_reshaper.ArabicReshaper(configuration={"support_ligatures": True})
    return _ARABIC_RESHAPER


def _arabic_reshaper_cache_clear():
    global _ARABIC_RESHAPER
    _ARABIC_RESHAPER = None


def _pdf_cell(value, *, reshape_arabic: bool = True, western: bool = True) -> str:
    from xml.sax.saxutils import escape
    text = _wd("" if value is None else str(value), western)
    joined = _bl_segments(text, lambda h: _pdf_cell(h, reshape_arabic=reshape_arabic, western=western))
    if joined is not None:
        return joined
    text = bl_resolve(text)
    if reshape_arabic and any("\u0600" <= char <= "\u06ff" for char in text):
        from bidi.algorithm import get_display
        text = get_display(_arabic_reshaper().reshape(text))
    return escape(text).replace("\n", "<br/>")


_ARABIC_RANGES = (
    ("\u0600", "\u06ff"),   # Arabic
    ("\u0750", "\u077f"),   # Arabic Supplement
    ("\u08a0", "\u08ff"),   # Arabic Extended-A
    ("\ufb50", "\ufdff"),   # Arabic Presentation Forms-A
    ("\ufe70", "\ufeff"),   # Arabic Presentation Forms-B (shaped glyphs)
)

LAYOUT_REFUSED = "تعذر إكمال العملية."


def build_document(document, story, **kwargs):
    """document.build, with reportlab's layout refusal turned into a report refusal.

    A flowable that cannot fit even an empty page (a table cell taller than the page, an Arabic paragraph that moves
    whole instead of splitting) makes reportlab raise LayoutError. Left alone it escaped the report routes as a 500,
    which is not an answer the clerk can act on. It becomes the approved generic refusal instead,
    the same sentence the one-sheet forms already use, so nothing new is worded here.
    """
    note_document_start()
    from reportlab.platypus.doctemplate import LayoutError

    try:
        return document.build(story, **kwargs)
    except LayoutError as exc:
        raise ValueError(LAYOUT_REFUSED) from exc


_RTL_PARAGRAPH_CLASS = None


def _has_arabic(text: str) -> bool:
    return any(lo <= char <= hi for char in text for lo, hi in _ARABIC_RANGES)


def _rtl_paragraph_class():
    """Built on first use so importing app.reports does not pull in reportlab."""
    global _RTL_PARAGRAPH_CLASS
    if _RTL_PARAGRAPH_CLASS is None:
        from reportlab.platypus import Paragraph as _Base

        class _RtlParagraph(_Base):
            """A Paragraph whose wrapped Arabic lines are drawn in reading order.

            Arabic cell text is pre-shaped to visual order before layout (see
            _pdf_cell), so the paragraph's own greedy fill puts the END of the
            text on the first line. Reversing the wrapped lines restores the
            reading order; the words inside each line already read correctly
            right to left. Single-line cells are untouched.
            """

            def wrap(self, availWidth, availHeight):  # noqa: N802 - reportlab API
                width, height = super().wrap(availWidth, availHeight)
                lines = getattr(self.blPara, "lines", None)
                if lines and len(lines) > 1:
                    lines.reverse()
                return width, height

            def split(self, availWidth, availHeight):  # noqa: N802 - reportlab API
                # An Arabic paragraph at a page boundary moves whole to the next page instead of splitting (
                # 7 Dec 2026: the split was the bug). Paragraph.split slices the lines wrap() has already reversed,
                # so a split paragraph would also scramble across pages; returning [] keeps both properties.
                return []

        _RTL_PARAGRAPH_CLASS = _RtlParagraph
    return _RTL_PARAGRAPH_CLASS


def pdf_direction(language: str):
    """A report PDF follows its language: Arabic right-aligned, English and Chinese left-aligned (Mo, 5 Dec 2026)."""
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    if language == "ar":
        return TA_RIGHT, "RIGHT"
    return TA_LEFT, "LEFT"


def _cell_paragraph(text: str, style):
    """PDF cell paragraph: RTL line order for Arabic text, plain otherwise."""
    from reportlab.platypus import Paragraph

    if _has_arabic(text):
        return _rtl_paragraph_class()(text, style)
    return Paragraph(text, style)


def _report_column_widths(rows, col_count: int, available: float, font_name: str, font_size: float) -> list[float]:
    """Column widths for the report PDF, measured from the cells instead of shared out evenly.

    A payroll sheet carries 28 columns: an equal share of an A4 landscape page is 14.1 mm, narrower than a name, so a
    name split mid-word (batch 50 item 15). Each column gets at least the width of its longest
    single word, so nothing splits inside a word, and the rest is shared in proportion to how much more each column
    wants. Values are read as text: the widths are a layout decision, never a figure.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    def text_of(value) -> str:
        if value is None:
            return ""
        if isinstance(value, (datetime, date)):
            return "00/00/0000"
        return str(value)

    floors = [0.0] * col_count
    preferred = [0.0] * col_count
    for row in rows:
        for index, value in enumerate(row[:col_count]):
            text = text_of(value)
            if not text:
                continue
            preferred[index] = max(preferred[index], stringWidth(text, font_name, font_size))
            for word in text.split():
                floors[index] = max(floors[index], stringWidth(word, font_name, font_size))
    padding = 6.0
    floors = [min(floor + padding, available) for floor in floors]
    preferred = [max(pref + padding, floor) for pref, floor in zip(preferred, floors)]
    total_floor = sum(floors)
    if total_floor >= available:
        # Even the words alone do not fit: scale the floors down and let the reader zoom rather than split a name.
        return [floor * available / total_floor for floor in floors]
    extra = [pref - floor for pref, floor in zip(preferred, floors)]
    spare = available - total_floor
    total_extra = sum(extra)
    if total_extra <= 0:
        return [floor + spare / col_count for floor in floors]
    return [floor + spare * want / total_extra for floor, want in zip(floors, extra)]


def build_hr_pdf(
    db: Session,
    start_date: date,
    end_date: date,
    employee_id: int | None = None,
    language: str = "en",
) -> bytes:
    """Build a printable PDF companion to the complete Excel workbook, in the admin's language."""
    if end_date < start_date:
        raise ValueError("End date must not precede start date.")

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, PageBreak, SimpleDocTemplate, Spacer, TableStyle

    arabic_font = _pdf_font_name()
    if language == "zh":
        font_name = _pdf_cjk_font_name()
    else:
        font_name = arabic_font
    if language == "zh":
        def cell(value):
            return _pdf_cell_cjk(value, arabic_font)
    else:
        cell = _pdf_cell
    workbook = load_workbook(BytesIO(build_hr_workbook(db, start_date, end_date, employee_id=employee_id, language=language)), read_only=True, data_only=True)
    output = BytesIO()
    page_size = landscape(A4)  # A4 everywhere; a hotel prints A4 
    document = SimpleDocTemplate(
        output,
        pagesize=page_size,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"M.Y. Business Hotel HR Report {start_date} - {end_date}",
        author="M.Y. Business Hotel HR System",
    )
    align, halign = pdf_direction(language)
    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "MYReportTitle", parent=base_styles["Title"], fontName=font_name,
        fontSize=16, leading=20, alignment=align, spaceAfter=5 * mm,
    )
    section_style = ParagraphStyle(
        "MYReportSection", parent=base_styles["Heading2"], fontName=font_name,
        fontSize=11, leading=14, alignment=align, spaceBefore=3 * mm, spaceAfter=2 * mm,
    )
    cell_style = ParagraphStyle(
        "MYReportCell", parent=base_styles["BodyText"], fontName=font_name,
        fontSize=6, leading=7.2, alignment=align, wordWrap=None,  # word-level wrap in all languages: CJK char-wrap splits pre-shaped Arabic mid-word; overlong CJK runs still split via splitLongWords
    )
    header_style = ParagraphStyle(
        "MYReportHeader", parent=cell_style, fontSize=6.5, leading=8,
        alignment=TA_CENTER, textColor=colors.white,
    )

    if language == "en":
        intro_title = f"M.Y. Business Hotel{_TITLE_SEP}HR Report"
        intro_period = f"Period from {start_date.strftime('%d/%m/%Y')} to {end_date.strftime('%d/%m/%Y')}"
        intro_note = "This report is for viewing and printing only; it does not change any data in the system."
    elif language == "zh":
        intro_title = f"M.Y. Business Hotel{_TITLE_SEP}人力资源报表"
        intro_period = f"期间：{start_date.strftime('%d/%m/%Y')} 至 {end_date.strftime('%d/%m/%Y')}"
        intro_note = "本报表仅供查看和打印，不会更改系统中的任何数据。"
    else:
        intro_title = f"M.Y. Business Hotel{_TITLE_SEP}تقرير الموارد البشرية"
        intro_period = f"الفترة من {start_date.strftime('%d/%m/%Y')} إلى {end_date.strftime('%d/%m/%Y')}"
        intro_note = "هذا التقرير للعرض والطباعة فقط، ولا يغيّر أي بيانات داخل النظام."
    from app.print_layout import pdf_logo

    def _print_cell(value, is_money):
        """A date column prints a date: the workbook holds a datetime and str() gave "2024-01-01 00:00:00"."""
        # A yes/no column prints a word, not True/False (batch 50 item 3).
        if isinstance(value, bool):
            return {"en": "Yes" if value else "No",
                    "zh": "是" if value else "否",
                    "ar": "نعم" if value else "لا"}[language]
        # dd/mm/yyyy, as the register and the payslip print (item O): the ISO date made the report
        # read as a third product.
        if isinstance(value, datetime):
            return value.date().strftime("%d/%m/%Y")
        if isinstance(value, date):
            return value.strftime("%d/%m/%Y")
        # Thousands separators and whole hours, as the register and the payslip print them (item O),
        # for money only: a count or a number of years printed "1,234" beside figures that were money, and the
        # separator made a headcount read as an amount (reviewer, 9 Dec 2026, REP-2).
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if is_money:
                from app.report_builder import _fmt_number
                return _fmt_number(value)
            # A number that is not money prints plain: the separator is for amounts only (reviewer, 9 Dec 2026,
            # REP-2). An attendance row printed "Worked minutes 1,235" beside Basic 6,000.
            return str(value) if isinstance(value, int) else f"{value:g}"
        return value

    story = pdf_logo() + [
        _cell_paragraph(cell(intro_title), title_style),
        _cell_paragraph(cell(intro_period), section_style),
        _cell_paragraph(cell(intro_note), cell_style),
        Spacer(1, 4 * mm),
    ]
    for sheet_index, sheet in enumerate(workbook.worksheets):
        rows = list(sheet.iter_rows(values_only=True))[_TITLE_BLOCK_ROWS:]  # the PDF has its own title
        if not rows:
            continue
        # Which columns carry money, read from the sheet's own header row in the language it printed in (REP-2).
        money_headers = {_legacy_L(name, language) for name in _MONEY_HEADERS}
        money_columns = {index for index, name in enumerate(rows[0]) if name in money_headers}
        story.append(_cell_paragraph(cell(sheet.title), section_style))
        formatted = []
        for row_index, row in enumerate(rows):
            style = header_style if row_index == 0 else cell_style
            formatted.append([_cell_paragraph(cell(_print_cell(value, index in money_columns)), style)
                              for index, value in enumerate(row)])
        col_count = max(1, len(rows[0]))
        available_width = page_size[0] - document.leftMargin - document.rightMargin
        widths = _report_column_widths(rows, col_count, available_width, font_name, cell_style.fontSize)
        table = LongTable(
            formatted,
            colWidths=widths,
            repeatRows=1,
            hAlign=halign,
            splitByRow=1,
        )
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
        if sheet_index < len(workbook.worksheets) - 1:
            story.append(PageBreak())
    workbook.close()
    # Every printed page carries the hotel, the document title, the period and page x of y (7 Dec 2026, batch 50
    # item 3): past page one this PDF had nothing but rows.
    from app.report_builder import _NumberedCanvas
    footer_text = f"{intro_title} — {intro_period}"
    build_document(document, story, canvasmaker=_NumberedCanvas.build(font_name, footer_text, language,
                                                            cell if language == "zh" else None,
                                                            header_text=footer_text))
    return output.getvalue()
