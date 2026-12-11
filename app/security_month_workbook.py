"""Empty monthly shift sheet for Security (Mo, 4 Dec 2026 18:20 and 18:22).

The sheet goes out empty and comes back filled: one row per day from day 1 to the end of the month, one column per active
security guard, a shift start time (HH:MM) or OFF in each cell. The layout is the one app/security_roster_import.py already
reads (a date column and one column per guard named as in the employee file), so the returned file goes through the existing
security roster upload and its day-by-day review. The system creates no shift here.

Three guards, the same ones the weekly sheet carries (app/schedule_workbook.py):
  1. the sheet is protected and only the entry cells are unlocked, so names, dates and layout cannot be edited;
  2. each entry cell only accepts a time or OFF (data validation, stop style);
  3. a hidden manifest holds the month, the guards and a check value, tied to the visible export reference.
Look and mechanics follow the weekly sheet (header colours, logo, print setup, export reference).
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from io import BytesIO
import json
from uuid import uuid4

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.workbook.protection import WorkbookProtection
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import select

from app.print_layout import set_xlsx_page
from app.department_workbook import CREAM, NAVY, _text
from app.models import Department, Employee
from app.schedule_workbook import LOGO, MANIFEST_SHEET, OFF, _check, _ltr, _natural

SECURITY_SHEET = 'جدول الأمن'
HEADER_ROW = 5
LANGUAGES = ('ar', 'en', 'zh')
# Every printed word on the sheet is in the language of the UI that exported it (Mo, 22 Nov 2026 04:16, "each UI clean in its
# own language"). Numbers, 08:00 and OFF stay as they are; the weekday column is printed in the sheet's language too
# (5 Dec 2026 18:24: the sheet must be clean in its own language), and the reader never uses the day name. The tab name, "Month" and "Date" reuse the
# approved i18n strings; the instruction, the wrong-value popup and the export-reference label were approved on
# 5 Dec 2026 18:20 (under Mo's general wording delegation) and are listed for Mo.
SHEET_TEXT = {
    'ar': dict(sheet='جدول الأمن', month='الشهر', date='التاريخ', reference='مرجع التصدير',
               instruction='أدخل في كل خانة وقت بداية الوردية (مثل {time}) أو {off}\nالخانة الفارغة غير مسجلة.',
               error_title='قيمة غير صحيحة', error='أدخل وقتاً مثل 08:00 أو OFF فقط.', colon=': '),
    'en': dict(sheet='Security Roster', month='Month', date='Date', reference='Export reference',
               instruction='Enter the shift start time in each cell (e.g. {time}) or {off}. An empty cell is not recorded.',
               error_title='Invalid value', error='Enter a time like 08:00 or OFF only.', colon=': '),
    'zh': dict(sheet='安保排班', month='月份', date='日期', reference='导出编号',
               instruction='在每个格子里填写班次开始时间（例如 {time}）或 {off}。空格视为未登记。',
               error_title='值无效', error='只能填写类似 08:00 的时间或 OFF。', colon='：'),
}


# Weekday column, Monday first: the sheet prints it in its own language and the reader accepts all three vocabularies.
WEEKDAYS = {
    'ar': ('الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد'),
    'en': ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'),
    'zh': ('星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'),
}


def _language(language) -> str:
    return language if language in LANGUAGES else 'ar'


def _reference(language, export_id) -> str:
    text = SHEET_TEXT[language]
    shown = _ltr(export_id) if language == 'ar' else str(export_id)
    return f"{text['reference']}{text['colon']}{shown}"
FIRST_GUARD_COLUMN = 3  # column A holds the weekday, B the date (the date header is the only one the reader matches)


@dataclass(frozen=True)
class MonthManifest:
    export_id: int
    department_id: int
    month_start: date
    employee_ids: tuple[int, ...]


def _security_department(db) -> Department:
    """The active security department, by the same name rule every other security path uses.

    This lookup compared the name to 'Security' whole, so a department named «الأمن» or «Security Dept» was refused
    here while the roster, the coverage check and the adapters resolved it (reviewer, 11 Dec 2026). is_security_name is
    the one rule, and it writes nothing.
    """
    from app.security_department import resolve_security_department

    # The same resolver the roster, the coverage check, the adapters and payroll use, so the sheet exported for the
    # security department is built on the department payroll counts on. Matching the name here and skipping the
    # remembered id built the sheet on «الأمن» (id 2) while everything else used the recorded Security (id 3)
    # (reviewer, 11 Dec 2026).
    department = resolve_security_department(db)
    if department is None:
        raise ValueError('Security department is not configured.')
    return department


def build_empty_month_workbook(db, month_start: date, *, export_id: int | None = None, logo_path=LOGO,
                               language: str = 'ar') -> bytes:
    if type(month_start) is not date or month_start.day != 1:
        raise ValueError('The month must start on day 1.')
    language = _language(language)
    text = SHEET_TEXT[language]
    department = _security_department(db)
    guards = sorted(db.scalars(select(Employee).where(Employee.department_id == department.id,
                                                      Employee.status == 'active')).all(),
                    key=lambda e: _natural(e.code))
    if len(guards) < 2:
        raise ValueError('Security needs at least two active employees.')
    names = [g.full_name.strip() for g in guards]
    if len({' '.join(n.casefold().split()) for n in names}) != len(names):
        raise ValueError('Two security employees share the same name.')
    if export_id is None:
        export_id = uuid4().int % (2 ** 31 - 1) + 1
    if type(export_id) is not int or not 0 < export_id < 2 ** 31:
        raise ValueError('export_id must be a positive 32-bit integer.')
    days = monthrange(month_start.year, month_start.month)[1]
    dates = [month_start + timedelta(days=n) for n in range(days)]
    last_col = FIRST_GUARD_COLUMN + len(guards) - 1
    first_row = HEADER_ROW + 1
    last_row = HEADER_ROW + days

    wb = Workbook()
    ws = wb.active
    ws.title = text['sheet']
    ws.sheet_view.rightToLeft = language == 'ar'
    ws.sheet_view.showGridLines = False
    for row in (1, 2, 3, 4):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
    _text(ws.cell(1, 1), 'M.Y. Business Hotel | ' + department.name)
    ws.cell(1, 1).font = Font(name='Arial', bold=True, size=16, color=NAVY)
    ws.row_dimensions[1].height = 58
    shown_month = _ltr(f"{month_start:%Y-%m}") if language == 'ar' else f"{month_start:%Y-%m}"
    _text(ws.cell(2, 1), f"{text['month']}{text['colon']}{shown_month}")
    ltr = _ltr if language == 'ar' else str
    _text(ws.cell(3, 1), text['instruction'].format(time=ltr('08:00'), off=ltr(OFF)))
    ws.row_dimensions[3].height = 36
    _text(ws.cell(4, 1), _reference(language, export_id))
    ws.row_dimensions[4].height = 24
    ws.freeze_panes = ws.cell(first_row, FIRST_GUARD_COLUMN)
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    # A4 with the shared margins, one page wide and never fitted onto one page tall (7 Dec 2026, batch 50 item 8).
    set_xlsx_page(ws, 'portrait' if len(guards) <= 6 else 'landscape')
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f'1:{HEADER_ROW}'
    ws.print_options.horizontalCentered = True
    ws.print_area = f'A1:{ws.cell(last_row, last_col).column_letter}{last_row}'
    ws.oddFooter.center.text = 'M.Y. Business Hotel | &P / &N'
    ws.protection.sheet = True
    ws.protection.selectLockedCells = False
    ws.protection.selectUnlockedCells = False
    if logo_path is not None:
        image = Image(logo_path)
        ratio = image.width / image.height
        image.height = 54
        image.width = round(54 * ratio)
        ws.add_image(image, 'A1')
    ws.column_dimensions['A'].width = 13
    ws.column_dimensions['B'].width = 15
    # The weekday column carries no header text: the reader treats any other header cell as an unknown guard.
    _text(ws.cell(HEADER_ROW, 2), text['date'])
    for n, guard in enumerate(guards):
        col = FIRST_GUARD_COLUMN + n
        _text(ws.cell(HEADER_ROW, col), names[n])
        ws.column_dimensions[ws.cell(HEADER_ROW, col).column_letter].width = 22
    ws.row_dimensions[HEADER_ROW].height = 30
    first_cell = ws.cell(first_row, FIRST_GUARD_COLUMN).coordinate
    validation = DataValidation(type='custom', allow_blank=True, formula1=(
        f'OR(UPPER({first_cell})="{OFF}",AND(ISNUMBER({first_cell}),{first_cell}>=0,{first_cell}<1))'))
    validation.errorTitle = text['error_title']
    validation.error = text['error']
    validation.showErrorMessage = True
    validation.errorStyle = 'stop'
    ws.add_data_validation(validation)
    thin = Side(style='thin', color='D6DAE0')
    for i, day in enumerate(dates):
        row = first_row + i
        _text(ws.cell(row, 1), WEEKDAYS[language][day.weekday()])
        _text(ws.cell(row, 2), f'{day:%Y-%m-%d}')
        ws.row_dimensions[row].height = 22
        for n in range(len(guards)):
            cell = ws.cell(row, FIRST_GUARD_COLUMN + n)
            cell.protection = Protection(locked=False)
            cell.number_format = 'hh:mm'
    validation.add(f'{first_cell}:{ws.cell(last_row, last_col).coordinate}')
    for row in ws:
        for cell in row:
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True, readingOrder=2 if language == 'ar' else 1)
            if cell.row != 1:
                cell.font = Font(name='Arial', size=10, color=NAVY)
            if cell.row == HEADER_ROW:
                cell.fill = PatternFill('solid', fgColor=NAVY)
                cell.font = Font(name='Arial', size=10, color='FFFFFF', bold=True)
            elif first_row <= cell.row <= last_row:
                cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                if cell.column <= 2:
                    cell.fill = PatternFill('solid', fgColor=CREAM)

    manifest = wb.create_sheet(MANIFEST_SHEET)
    data = {'version': 1, 'kind': 'security_month', 'export_id': export_id, 'department_id': department.id,
            'month_start': month_start.isoformat(), 'employee_ids': [g.id for g in guards],
            'header_row': HEADER_ROW, 'first_guard_column': FIRST_GUARD_COLUMN}
    _text(manifest.cell(1, 1), json.dumps({**data, 'check': _check(data)}, separators=(',', ':')))
    manifest.sheet_state = 'veryHidden'
    manifest.protection.sheet = True
    wb.security = WorkbookProtection(lockStructure=True)
    stream = BytesIO()
    wb.save(stream)
    return stream.getvalue()


def read_month_manifest(payload: bytes) -> MonthManifest:
    """The hidden manifest of a returned month file; ValueError when missing, altered or not tied to the visible reference."""
    wb = load_workbook(BytesIO(payload), data_only=False, keep_links=False)
    try:
        # The tab name and the reference text are in the exporting UI's language: accept any of the three.
        sheet_name = next((name for name in wb.sheetnames if name in {t['sheet'] for t in SHEET_TEXT.values()}), None)
        if MANIFEST_SHEET not in wb.sheetnames or sheet_name is None:
            raise ValueError('Not a security month export.')
        try:
            values = json.loads(wb[MANIFEST_SHEET].cell(1, 1).value)
            check = values.pop('check')
            if _check(values) != check or values.get('kind') != 'security_month':
                raise ValueError('Manifest was changed.')
            if wb[sheet_name].cell(4, 1).value not in {_reference(code, values['export_id']) for code in LANGUAGES}:
                raise ValueError('Export reference does not match the file.')
            return MonthManifest(int(values['export_id']), int(values['department_id']),
                                 date.fromisoformat(values['month_start']), tuple(int(x) for x in values['employee_ids']))
        except (TypeError, KeyError, json.JSONDecodeError) as error:
            raise ValueError('Manifest is damaged.') from error
    finally:
        wb.close()


def check_exported_month(payload: bytes, work_dates) -> tuple[date | None, tuple[date, ...]]:
    """The month a file exported from this screen was made for, and the dates in it that fall outside that month.

    A file with no valid export reference (one made by hand, or one whose manifest was changed) returns (None, ()): it is
    not rejected, it only cannot be checked. Nothing here decides what to do with the answer.
    """
    try:
        month_start = read_month_manifest(payload).month_start
    except ValueError:
        return None, ()
    outside = tuple(sorted({day for day in work_dates
                            if (day.year, day.month) != (month_start.year, month_start.month)}))
    return month_start, outside
