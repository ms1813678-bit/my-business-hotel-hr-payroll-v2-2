"""Empty weekly shift-schedule workbook for housekeeping and reception (U2).

Mo, 4 Dec 2026: the system never creates shifts. It exports an EMPTY week (Saturday to Friday) that the department fills
in (a shift start time HH:MM, one leave name, or OFF per employee per day) and returns later. This module only builds the
file and reads back its hidden manifest; reading the returned cells belongs to U3. Look and mechanics follow
app/department_workbook.py (header colours, logo, protected sheet, locked structure, export reference).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import Path
from uuid import uuid4

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.workbook.protection import WorkbookProtection
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import select

from app.department_workbook import CREAM, FIRST_EMPLOYEE_ROW, GOLD, NAVY, _text
from app.models import Department, Employee, LeaveType

SCHEDULE_SHEET = 'جدول الأسبوع'
LISTS_SHEET = 'Lists'
MANIFEST_SHEET = 'Manifest'
OFF = 'OFF'
SATURDAY = 5  # date.weekday()
ALLOWED_DEPARTMENTS = ('housekeeping', 'reception')
WEEKDAYS_AR = {0: 'الاثنين', 1: 'الثلاثاء', 2: 'الأربعاء', 3: 'الخميس', 4: 'الجمعة', 5: 'السبت', 6: 'الأحد'}
LOGO = Path(__file__).resolve().parent / 'static' / 'hotel-logo-print-approved.png'
FIRST_DAY_COLUMN = 3


def _ltr(value) -> str:
    # Isolate Latin text and digits so they keep their order inside an Arabic sentence.
    return f'\u2066{value}\u2069'


def _reference_text(export_id) -> str:
    return f'مرجع التصدير: {_ltr(export_id)}'


@dataclass(frozen=True)
class WeekManifest:
    export_id: str
    department_id: int
    department: str
    week_start: date
    employee_ids: tuple[int, ...]


def _natural(code: str):
    return [(0, int(p), '') if p.isdigit() else (1, 0, p) for p in re.findall(r'\d+|\D+', code)]


def _department(db, department_id: int) -> Department:
    department = db.get(Department, department_id)
    if department is None:
        raise ValueError('Department not found.')
    names = {(department.name or '').strip().lower(), (department.name_en or '').strip().lower()}
    if not names & set(ALLOWED_DEPARTMENTS):
        raise ValueError('Weekly schedule export is for housekeeping and reception only.')
    return department


def _manifest_digest(rows) -> str:
    return sha256(json.dumps(rows, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def _manifest_rows(export_id, department_id, department, week_start, employee_ids):
    return [['export_id', export_id], ['department_id', str(department_id)], ['department', department],
            ['week_start', week_start.isoformat()], ['employee_ids', ','.join(str(i) for i in employee_ids)]]


def build_empty_week_workbook(db, department_id: int, week_start: date, *, export_id: str | None = None,
                              logo_path: Path | None = LOGO) -> bytes:
    if type(week_start) is not date or week_start.weekday() != SATURDAY:
        raise ValueError('The week must start on a Saturday.')
    department = _department(db, department_id)
    employees = sorted(db.scalars(select(Employee).where(Employee.department_id == department.id,
                                                        Employee.status == 'active')).all(),
                       key=lambda e: _natural(e.code))
    if not employees:
        raise ValueError('The department has no active employees.')
    leaves = []
    for leave in db.scalars(select(LeaveType).where(LeaveType.active.is_(True)).order_by(LeaveType.id)):
        name = (leave.name_ar or '').strip()
        if name and name.upper() != OFF and name not in leaves:
            leaves.append(name)
    export_id = export_id or sha256(
        f'{department.id}|{week_start}|{[e.id for e in employees]}|{uuid4().hex}'.encode()).hexdigest()[:32]
    dates = [week_start + timedelta(days=n) for n in range(7)]
    last_col = FIRST_DAY_COLUMN + 6
    last_row = FIRST_EMPLOYEE_ROW + len(employees) - 1

    wb = Workbook()
    ws = wb.active
    ws.title = SCHEDULE_SHEET
    ws.sheet_view.rightToLeft = True
    ws.sheet_view.showGridLines = False
    for row in (1, 2, 3, 4):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
    _text(ws.cell(1, 1), 'M.Y. BUSINESS HOTEL | ' + department.name)
    ws.cell(1, 1).font = Font(name='Arial', bold=True, size=16, color=NAVY)
    ws.row_dimensions[1].height = 58
    _text(ws.cell(2, 1), f'الأسبوع: {_ltr(f"{dates[0]:%Y-%m-%d}")} إلى {_ltr(f"{dates[-1]:%Y-%m-%d}")}')
    _text(ws.cell(3, 1), f'أدخل في كل خانة وقت بداية الوردية (مثل {_ltr("08:00")}) أو اسم إجازة واحد أو {_ltr(OFF)}\nالخانة الفارغة غير مسجلة.')
    ws.row_dimensions[3].height = 36
    _text(ws.cell(4, 1), _reference_text(export_id))
    ws.row_dimensions[4].height = 24
    ws.freeze_panes = 'C7'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = '1:6'
    ws.print_options.horizontalCentered = True
    legend_row = last_row + 2
    ws.print_area = f'A1:{ws.cell(legend_row + 1, last_col).column_letter}{legend_row + 1}'
    ws.oddFooter.center.text = 'M.Y. BUSINESS HOTEL | &P / &N'
    ws.protection.sheet = True
    ws.protection.selectLockedCells = False
    ws.protection.selectUnlockedCells = False
    if logo_path is not None:
        image = Image(logo_path)
        ratio = image.width / image.height
        image.height = 54
        image.width = round(54 * ratio)
        ws.add_image(image, 'B1')
    ws.column_dimensions['A'].width = 13
    ws.column_dimensions['B'].width = 28
    ws.merge_cells('A5:A6')
    ws.merge_cells('B5:B6')
    _text(ws['A5'], 'الكود')
    _text(ws['B5'], 'الاسم')
    for n, day in enumerate(dates):
        col = FIRST_DAY_COLUMN + n
        _text(ws.cell(5, col), WEEKDAYS_AR[day.weekday()])
        _text(ws.cell(6, col), f'{day:%Y-%m-%d}')
        ws.column_dimensions[ws.cell(6, col).column_letter].width = 16
    ws.row_dimensions[5].height = 24
    ws.row_dimensions[6].height = 26

    # Hidden list of the existing leave names plus OFF, used by the validation rule.
    lists = wb.create_sheet(LISTS_SHEET)
    for i, value in enumerate(leaves + [OFF], start=1):
        _text(lists.cell(i, 1), value)
    lists.sheet_state = 'hidden'
    lists.protection.sheet = True
    list_ref = f"{LISTS_SHEET}!$A$1:$A${len(leaves) + 1}"

    first_cell = ws.cell(FIRST_EMPLOYEE_ROW, FIRST_DAY_COLUMN).coordinate
    validation = DataValidation(type='custom', allow_blank=True, formula1=(
        f'OR(COUNTIF({list_ref},{first_cell})>0,AND(ISNUMBER({first_cell}),{first_cell}>=0,{first_cell}<1))'))
    validation.errorTitle = 'قيمة غير صحيحة'
    validation.error = 'أدخل وقتاً مثل 08:00 أو اسم إجازة من القائمة أو OFF فقط.'
    validation.showErrorMessage = True
    validation.errorStyle = 'stop'
    ws.add_data_validation(validation)
    thin = Side(style='thin', color='D6DAE0')
    for i, employee in enumerate(employees):
        row = FIRST_EMPLOYEE_ROW + i
        _text(ws.cell(row, 1), employee.code)
        _text(ws.cell(row, 2), employee.full_name)
        ws.row_dimensions[row].height = 26
        for n in range(7):
            cell = ws.cell(row, FIRST_DAY_COLUMN + n)
            cell.protection = Protection(locked=False)
            cell.number_format = 'hh:mm'
    validation.add(f'{first_cell}:{ws.cell(last_row, last_col).coordinate}')
    # Legend: the allowed words, so a printed sheet shows them too.
    for index, label in enumerate(leaves + [OFF]):
        first = 1 + index * last_col // (len(leaves) + 1)
        last = (index + 1) * last_col // (len(leaves) + 1) if index < len(leaves) else last_col
        if last > first:
            ws.merge_cells(start_row=legend_row, start_column=first, end_row=legend_row, end_column=last)
        _text(ws.cell(legend_row, first), label)
    ws.row_dimensions[legend_row].height = 23
    for row in ws:
        for cell in row:
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True, readingOrder=2)
            if cell.row != 1:
                cell.font = Font(name='Arial', size=10, color=NAVY, bold=cell.row in (5, 6))
            if cell.row in (5, 6):
                cell.fill = PatternFill('solid', fgColor=NAVY)
                cell.font = Font(name='Arial', size=10, color='FFFFFF', bold=True)
            elif FIRST_EMPLOYEE_ROW <= cell.row <= last_row:
                cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                if cell.column <= 2:
                    cell.fill = PatternFill('solid', fgColor=CREAM)
            elif cell.row == legend_row and cell.value is not None:
                cell.fill = PatternFill('solid', fgColor=CREAM)
                cell.border = Border(left=thin, right=thin, top=Side(style='thin', color=GOLD), bottom=thin)

    manifest = wb.create_sheet(MANIFEST_SHEET)
    rows = _manifest_rows(export_id, department.id, department.name, week_start, [e.id for e in employees])
    for i, (key, value) in enumerate(rows, start=1):
        _text(manifest.cell(i, 1), key)
        _text(manifest.cell(i, 2), value)
    _text(manifest.cell(len(rows) + 1, 1), 'digest')
    _text(manifest.cell(len(rows) + 1, 2), _manifest_digest(rows))
    manifest.sheet_state = 'veryHidden'
    manifest.protection.sheet = True
    wb.security = WorkbookProtection(lockStructure=True)
    stream = BytesIO()
    wb.save(stream)
    return stream.getvalue()


def read_week_manifest(payload: bytes) -> WeekManifest:
    """Read the hidden manifest of a returned file. Raises ValueError if it is missing, altered, or not tied to the
    visible export reference."""
    wb = load_workbook(BytesIO(payload), data_only=False, keep_links=False)
    try:
        if MANIFEST_SHEET not in wb.sheetnames or SCHEDULE_SHEET not in wb.sheetnames:
            raise ValueError('Not a weekly schedule export.')
        sheet = wb[MANIFEST_SHEET]
        pairs = [[str(sheet.cell(r, 1).value), str(sheet.cell(r, 2).value)] for r in range(1, 7)]
        if [p[0] for p in pairs] != ['export_id', 'department_id', 'department', 'week_start', 'employee_ids', 'digest']:
            raise ValueError('Manifest is damaged.')
        rows, digest = pairs[:5], pairs[5][1]
        if _manifest_digest(rows) != digest:
            raise ValueError('Manifest was changed.')
        values = dict(rows)
        if wb[SCHEDULE_SHEET].cell(4, 1).value != _reference_text(values['export_id']):
            raise ValueError('Export reference does not match the file.')
        ids = tuple(int(x) for x in values['employee_ids'].split(',') if x)
        return WeekManifest(values['export_id'], int(values['department_id']), values['department'],
                            date.fromisoformat(values['week_start']), ids)
    finally:
        wb.close()
