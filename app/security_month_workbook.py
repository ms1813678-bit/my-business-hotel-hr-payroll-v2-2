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



# The month is printed by name, like every other sheet the system prints («نوفمبر 2026» on the payslip and the register):
# a bare 2026-12 on one page and a month name on the next reads as two different documents (15 Dec 2026). The export
# reference stays a number - it is not a date.
MONTHS = {
    'ar': ('يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر'),
    'en': ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
           'November', 'December'),
    'zh': ('1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月'),
}


def _month_label(language: str, month_start: date) -> str:
    """The month as the other sheets print it: the name in the sheet's own language, then the year."""
    name = MONTHS[language][month_start.month - 1]
    return f'{month_start.year}年{name}' if language == 'zh' else f'{name} {month_start.year}'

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


def _sheet_title(name: str, code: str, taken) -> str:
    """A stable tab name per guard: his name, cut to Excel's 31 characters, and made unique with his code.

    Excel refuses []:*?/\\ in a tab name and repeats are not allowed. The name is what the import reads back, so it is
    built the same way every export: the guard's own name first, and the code only when the name cannot be used alone.
    """
    cleaned = ''.join(' ' if ch in '[]:*?/\\' else ch for ch in str(name or '').strip()) or str(code)
    title = cleaned[:31]
    if title.casefold() not in {existing.casefold() for existing in taken}:
        return title
    suffix = f' {code}'
    return (cleaned[:31 - len(suffix)] + suffix)[:31]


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
    # One sheet per guard (Mo, 15 Dec 2026: "قسم الجدول ل كل شخص يبقى لوحده", and he chose one page per employee). A
    # single grid of employee columns made each guard read a row of other people's shifts to find his own, and printed
    # three people across one page. The cover sheet keeps the month, the instruction and the export reference in the
    # place the manifest reader already looks for them, so a returned file is still tied to its export.
    cover = wb.active
    cover.title = text['sheet']
    cover.sheet_view.rightToLeft = language == 'ar'
    cover.sheet_view.showGridLines = False
    for row in (1, 2, 3, 4):
        cover.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
    _text(cover.cell(1, 1), 'M.Y. Business Hotel | ' + department.name)
    cover.cell(1, 1).font = Font(name='Arial', bold=True, size=16, color=NAVY)
    cover.row_dimensions[1].height = 58
    shown_month = _month_label(language, month_start)
    _text(cover.cell(2, 1), f"{text['month']}{text['colon']}{shown_month}")
    ltr = _ltr if language == 'ar' else str
    _text(cover.cell(3, 1), text['instruction'].format(time=ltr('08:00'), off=ltr(OFF)))
    cover.row_dimensions[3].height = 36
    _text(cover.cell(4, 1), _reference(language, export_id))
    cover.row_dimensions[4].height = 24
    _text(cover.cell(6, 1), ' | '.join(names))
    cover.column_dimensions['A'].width = 22
    cover.column_dimensions['B'].width = 22
    cover.column_dimensions['C'].width = 22
    if logo_path is not None:
        image = Image(logo_path)
        ratio = image.width / image.height
        image.height = 54
        image.width = round(54 * ratio)
        cover.add_image(image, 'A1')

    thin = Side(style='thin', color='D6DAE0')
    for guard, name in zip(guards, names):
        ws = wb.create_sheet(_sheet_title(name, guard.code, wb.sheetnames))
        ws.sheet_view.rightToLeft = language == 'ar'
        ws.sheet_view.showGridLines = False
        for row in (1, 2, 3, 4):
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
        _text(ws.cell(1, 1), 'M.Y. Business Hotel | ' + department.name)
        ws.cell(1, 1).font = Font(name='Arial', bold=True, size=16, color=NAVY)
        ws.row_dimensions[1].height = 58
        _text(ws.cell(2, 1), f"{name} | {text['month']}{text['colon']}{shown_month}")
        ws.cell(2, 1).font = Font(name='Arial', bold=True, size=12, color=NAVY)
        ws.row_dimensions[2].height = 26
        _text(ws.cell(3, 1), text['instruction'].format(time=ltr('08:00'), off=ltr(OFF)))
        ws.row_dimensions[3].height = 36
        _text(ws.cell(4, 1), _reference(language, export_id))
        ws.row_dimensions[4].height = 24
        if logo_path is not None:
            image = Image(logo_path)
            ratio = image.width / image.height
            image.height = 40
            image.width = round(40 * ratio)
            ws.add_image(image, 'C1')
        ws.column_dimensions['A'].width = 13
        ws.column_dimensions['B'].width = 15
        ws.column_dimensions['C'].width = 18
        # The guard's own column header is his name, so the reader recognises the sheet by the same alias it uses in the
        # old grid, and the weekday column carries no header text at all.
        _text(ws.cell(HEADER_ROW, 2), text['date'])
        _text(ws.cell(HEADER_ROW, FIRST_GUARD_COLUMN), name)
        ws.row_dimensions[HEADER_ROW].height = 30
        first_cell = ws.cell(first_row, FIRST_GUARD_COLUMN).coordinate
        validation = DataValidation(type='custom', allow_blank=True, formula1=(
            f'OR(UPPER({first_cell})="{OFF}",AND(ISNUMBER({first_cell}),{first_cell}>=0,{first_cell}<1))'))
        validation.errorTitle = text['error_title']
        validation.error = text['error']
        validation.showErrorMessage = True
        validation.errorStyle = 'stop'
        ws.add_data_validation(validation)
        for i, day in enumerate(dates):
            row = first_row + i
            _text(ws.cell(row, 1), WEEKDAYS[language][day.weekday()])
            # Day/month/year, the shape every attendance and schedule file uses (Mo's rule): a month-first date is
            # read as the wrong month on a sheet that comes back from a manager (15 Dec 2026).
            _text(ws.cell(row, 2), f'{day:%d/%m/%Y}')
            ws.row_dimensions[row].height = 22
            cell = ws.cell(row, FIRST_GUARD_COLUMN)
            cell.protection = Protection(locked=False)
            cell.number_format = 'hh:mm'
        validation.add(f'{first_cell}:{ws.cell(last_row, FIRST_GUARD_COLUMN).coordinate}')
        for row in ws:
            for cell in row:
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True,
                                           readingOrder=2 if language == 'ar' else 1)
                if cell.row != 1:
                    cell.font = Font(name='Arial', size=10, color=NAVY)
                if cell.row == HEADER_ROW:
                    cell.fill = PatternFill('solid', fgColor=NAVY)
                    cell.font = Font(name='Arial', size=10, color='FFFFFF', bold=True)
                elif first_row <= cell.row <= last_row:
                    cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                    if cell.column <= 2:
                        cell.fill = PatternFill('solid', fgColor=CREAM)
        # One guard, one page: portrait, the header rows repeat, and the print area stops at the guard's own column.
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        set_xlsx_page(ws, 'portrait')
        ws.page_setup.fitToWidth = 1
        # One guard is one page (Mo, 15 Dec 2026, shape 2): 31 day rows fit, so the sheet is fitted to a single page
        # rather than allowed to spill a second page of dates with an empty value column.
        ws.page_setup.fitToHeight = 1
        ws.print_title_rows = f'1:{HEADER_ROW}'
        ws.print_options.horizontalCentered = True
        ws.print_area = f'A1:{ws.cell(last_row, FIRST_GUARD_COLUMN).column_letter}{last_row}'
        ws.oddFooter.center.text = 'M.Y. Business Hotel | &P / &N'
        ws.protection.sheet = True
        ws.protection.selectLockedCells = False
        ws.protection.selectUnlockedCells = False

    manifest = wb.create_sheet(MANIFEST_SHEET)
    data = {'version': 2, 'kind': 'security_month', 'export_id': export_id, 'department_id': department.id,
            'month_start': month_start.isoformat(), 'employee_ids': [g.id for g in guards],
            'header_row': HEADER_ROW, 'first_guard_column': FIRST_GUARD_COLUMN,
            'layout': 'one_sheet_per_guard',
            'sheets': [_sheet_title(name, guard.code, []) for guard, name in zip(guards, names)]}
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
