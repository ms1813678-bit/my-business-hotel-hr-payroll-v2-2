"""Read the hotel's own monthly attendance sheet: one letter per day, a blank day cell means worked.

The owner settled the meaning of the blank cell on 10 Dec 2026 13:30 : «يوم شغل ومتجمعين في
الاخر» — the blank cell is a working day, the letters are the exceptions (W weekly rest, A annual, S sick,
U unpaid, H official holiday), and the counts are gathered at the end of the sheet.

A blank is a working day under one condition only: it sits in a real day cell of a known employee inside his
service period. Anything else — a row that stops before the last day column, a day column the sheet does not
carry, a truncated sheet, an employee the directory does not know, a day outside his service — is missing
evidence, never work. Guessing here pays every employee for days he did not work, so the reader refuses
plainly instead.

This module only reads. It does not match employees against the database, persist, evaluate formulas or
change any attendance record. The fingerprint importer (`app.attendance_import.py`), the twelve-month legacy
reader (`app.legacy_department_evidence.py`) and the department workbook (`app.department_workbook.py`) are
untouched: their blank stays "not recorded", because those are different files.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.cell.read_only import EmptyCell
from openpyxl.utils import get_column_letter

from app.attendance_import import canonical_key, normalize

# One letter per day cell; the blank cell is the sixth state and is not a code.
GRID_CODES = ('W', 'A', 'S', 'U', 'H')

# A sheet often carries a serial column before the real code. The serial is only used when no column
# names itself as the employee's identifier, so a row's identity never becomes its row number.
CODE_HEADERS = {
    'id', 'code', 'ac-no', 'ac no', 'ac-no.', 'ac no.', 'employee id', 'employee code', 'user id',
    'pin', 'كود', 'رقم الموظف', 'كود الموظف',
}
SERIAL_HEADERS = {'no', 'no.', 'n', 'م', 'مسلسل', 'رقم'}
NAME_HEADERS = {'name', 'employee name', 'employee', 'اسم', 'الاسم', 'اسم الموظف'}
TOTAL_LABELS = {'total', 'totals', 'sum', 'الإجمالي', 'الاجمالي', 'المجموع', 'إجمالي', 'اجمالي'}

# The owner's file limits, the same numbers every import path uses: 20,000 rows / 128 columns /
# 300,000 cells / 5 MB (decision of 1 Dec 2026 20:51–20:53).
MAX_BYTES = 5_000_000
MAX_ROWS = 20_000
MAX_COLUMNS = 128
MAX_CELLS = 300_000
HEADER_SCAN_ROWS = 40

REASONS = {
    'row_incomplete': 'الصف واقف قبل آخر عمود يوم، فالباقي مش دليل إنه فاضي',
    'unknown_employee': 'الموظف مش معروف في القاعدة',
    'ambiguous_employee': 'فيه أكتر من موظف بنفس الكود أو الاسم',
    'missing_employee_code': 'الصف مفيهوش كود موظف',
    'outside_service': 'اليوم بره فترة خدمة الموظف',
    'outside_service_with_code': 'اليوم بره فترة خدمة الموظف وعليه حرف، فمحتاج مراجعة',
    'hire_date_unknown': 'تاريخ تعيين الموظف مش موجود، فمينفعش نحدد أي يوم شغل',
    'duplicate_employee_row': 'الموظف مكرر في الشيت أكتر من مرة',
    'unknown_day_code': 'الخانة فيها حاجة مش حرف من W/A/S/U/H',
    'formula_in_day_cell': 'الخانة معادلة، والقارئ مش بينفّذ معادلات',
    'name_mismatch': 'الاسم في الشيت مش مطابق للاسم في القاعدة، والكود هو اللي اتعتمد عليه',
}


class MonthGridStructureError(ValueError):
    """The file cannot say what its day cells are, so no blank in it can be a working day.

    `reason` is the machine-readable cause; `details` carries the numbers the screen needs (how many day
    columns were found, which columns claimed to be days) so the message names the defect instead of
    saying "invalid file".
    """

    def __init__(self, reason, message, **details):
        self.reason = reason
        self.details = details
        super().__init__(f'{reason}: {message}')


@dataclass(frozen=True)
class GridEmployee:
    """One employee as the directory knows him. Dates are the service period the caller verified."""

    employee_id: int
    code: str | None
    name: str | None
    hire_date: date | None
    end_work_date: date | None = None


@dataclass(frozen=True)
class SourceRow:
    sheet_row: int
    code_value: str | None
    name_value: str | None
    day_values: tuple[object, ...]
    day_present: tuple[bool, ...]
    carries_day_block: bool


@dataclass(frozen=True)
class MonthGridEvidence:
    """What the file itself says. No identity matching, no blank read as work."""

    source_identity: str
    source_sha256: str
    original_bytes: bytes
    year: int
    month: int
    sheet: str
    header_row: int
    day_columns: tuple[int, ...]
    code_column: int
    name_column: int | None
    count_columns: tuple[int, ...]
    rows: tuple[SourceRow, ...]


@dataclass(frozen=True)
class DayOutcome:
    employee_id: int | None
    work_date: date
    status: str  # 'code' | 'worked' | 'insufficient'
    code: str | None
    reason: str | None
    coordinate: str
    raw_value: str | None

    @property
    def is_work(self) -> bool:
        return self.status == 'worked'

    @property
    def blocks_import(self) -> bool:
        """Only missing evidence blocks an import. A day outside the service period is resolved, not unknown:
        the hire and end dates come from the employee's register, so the day is known to be no work — and
        blocking on it would make every month with a mid-month hire unimportable (10 Dec 2026)."""
        return self.status == 'insufficient'


@dataclass(frozen=True)
class ResolvedEmployeeRow:
    employee_id: int | None
    source_code: str | None
    source_name: str | None
    sheet_row: int
    days: tuple[DayOutcome, ...]
    issues: tuple[str, ...]

    @property
    def worked_days(self) -> int:
        return sum(1 for day in self.days if day.status == 'worked')

    @property
    def code_counts(self) -> dict:
        counts = {code: 0 for code in GRID_CODES}
        for day in self.days:
            if day.status == 'code':
                counts[day.code] += 1
        return counts

    @property
    def insufficient_days(self) -> int:
        return sum(1 for day in self.days if day.status == 'insufficient')

    @property
    def outside_service_days(self) -> int:
        return sum(1 for day in self.days if day.status == 'outside_service')


@dataclass(frozen=True)
class SheetDiagnosis:
    """One reason for the whole sheet, instead of the same reason repeated on every day of every row.

    The rule does not change: a day that is not evidence stays not evidence. What changes is what the screen
    says. A sheet whose rows stop before the last day column produces thirty-one identical reasons per
    employee, and the reader of that screen cannot tell the sheet's defect from the employee's month. One
    sentence, with what to do about it, and a clear verdict that nothing is imported.
    """

    code: str
    sentence: str
    incomplete_rows: int
    total_rows: int


@dataclass(frozen=True)
class MonthGridResolution:
    source_sha256: str
    sheet: str
    rows: tuple[ResolvedEmployeeRow, ...]
    issues: tuple[str, ...]
    diagnosis: SheetDiagnosis | None = None

    @property
    def importable(self) -> bool:
        """Nothing here may be imported while the sheet itself is the defect, or while any day is missing
        evidence: the caller shows the reasons and HR fixes the file first. A day outside service is not
        missing evidence and does not block."""
        if self.diagnosis is not None:
            return False
        return all(not day.blocks_import for row in self.rows for day in row.days)

    @property
    def outside_service_employees(self) -> int:
        """How many employees the month only partly covers, so the screen can say so once."""
        return sum(1 for row in self.rows if row.outside_service_days)

    @property
    def outside_service_days(self) -> int:
        return sum(row.outside_service_days for row in self.rows)


def _day_number(value):
    """The day number a header cell carries, or None. Integers, integral floats and digit text only."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (datetime, date)):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not value.is_integer():
            return None
        number = int(value)
        return number if 1 <= number <= 60 else None
    text = normalize(value)
    if text.isdigit() and 1 <= len(text) <= 2:
        number = int(text)
        return number if 1 <= number <= 60 else None
    return None


def _text(value):
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text or None


def _present(cell) -> bool:
    """A cell the sheet really carries: it has a value, a style (the hotel colours its cells), or a
    coordinate of its own. A gap in a read-only row is an EmptyCell and carries neither."""
    return not isinstance(cell, EmptyCell)


def _sheet_rows(ws):
    rows = []
    for index, row in enumerate(ws.iter_rows(), start=1):
        if index > MAX_ROWS or len(row) > MAX_COLUMNS:
            raise MonthGridStructureError(
                'file_bounds_exceeded', 'الشيت أكبر من الحد المسموح للصفوف أو الأعمدة')
        rows.append(list(row))
    return rows


def _is_first_day(value):
    """A day strip starts at day 1 and nowhere else.

    A header whose days start at 2 still reads cleanly as 31 columns, and every day would then be read one
    column to the left of its own date: a silent shift in dates rather than a refusal, which is worse, because
    the file looks read and the money comes out wrong.
    """
    return _day_number(value) == 1


def _day_run(values):
    """The longest run of day numbers 1,2,3… in one row: (start index, length). (-1, 0) when none."""
    best_start, best_length = -1, 0
    for index, value in enumerate(values):
        if not _is_first_day(value):
            continue
        length, cursor = 1, index + 1
        while cursor < len(values) and _day_number(values[cursor]) == length + 1:
            length += 1
            cursor += 1
        if length > best_length:
            best_start, best_length = index, length
    return best_start, best_length


def _days_in_month(year, month):
    """One place for the month's length, so a test can break the count rule and watch the refusal go."""
    return monthrange(year, month)[1]


def _row_carries_day_block(row):
    """A row is complete only when every one of its day cells is really there.

    Not just the last one: a row with a hole in the middle and a letter at the end reached the last column
    and its hole read as eleven working days (review, 10 Dec 2026). A cell the sheet does not carry is not a
    blank cell, and only a blank cell is a working day."""
    return row.carries_day_block


def _hire_date_known(employee):
    """A hire date the register does not carry is missing evidence, not an employee inside service: without
    it no day of the month can be settled as work (review, 10 Dec 2026)."""
    return employee.hire_date is not None


def _inside_service(employee, work_date):
    """A day counts only inside the service period the caller verified for this employee."""
    after_hire = not employee.hire_date or work_date >= employee.hire_date
    before_end = not employee.end_work_date or work_date <= employee.end_work_date
    return after_hire and before_end


def _identity_columns(header, day_start):
    labels = [normalize(header[index]) if index < len(header) else '' for index in range(day_start)]
    code_column = next((index for index, label in enumerate(labels) if label in CODE_HEADERS), None)
    if code_column is None:
        code_column = next((index for index, label in enumerate(labels) if label in SERIAL_HEADERS), None)
    name_column = next((index for index, label in enumerate(labels) if label in NAME_HEADERS), None)
    return code_column, name_column


def _open_workbook(payload):
    """The container guards and the workbook, in one place so the shape scan and the read refuse alike."""
    if not isinstance(payload, bytes) or not 1 <= len(payload) <= MAX_BYTES:
        raise ValueError('Bounded original source bytes required.')
    try:
        with ZipFile(BytesIO(payload)) as container:
            members = container.infolist()
            if len(members) > 3000 or sum(member.file_size for member in members) > 60_000_000:
                raise MonthGridStructureError('file_bounds_exceeded', 'الشيت أكبر من الحد المسموح لعدد الخانات')
            names = [member.filename for member in members]
            if len(set(names)) != len(names) or any('vbaproject' in name.lower() for name in names):
                raise MonthGridStructureError('ambiguous_container', 'ملف فيه وحدات ماكرو أو أجزاء مكررة مرفوض')
        return load_workbook(BytesIO(payload), read_only=True, data_only=False, keep_links=False)
    except BadZipFile as exc:
        raise MonthGridStructureError('invalid_container', 'الملف مش ملف إكسل صالح') from exc


def _header_run(rows):
    """The longest day strip in a sheet's first rows: (header index, first day column, length) or None.

    A single 1 in a row is an employee code, not a day strip: the shortest month has 28 days, so anything
    shorter than two in a row is not a header (found 10 Dec 2026).
    """
    found = None
    for index, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        start, length = _day_run([cell.value for cell in row])
        if length >= 2 and (found is None or length > found[2]):
            found = (index, start, length)
    return found


def scan_month_grid(payload):
    """Each sheet and the length of the day strip it carries, with no month named.

    This is the shape check the import path needs before it can name a month: a workbook whose sheet carries
    a run of day numbers is the hotel's monthly register, and the punch importer's refusal is the wrong
    sentence for it. A sheet with no day strip reports 0.
    """
    workbook = _open_workbook(payload)
    try:
        scanned = []
        for worksheet in workbook.worksheets:
            found = _header_run(_sheet_rows(worksheet))
            scanned.append((worksheet.title, found[2] if found else 0))
        return tuple(scanned)
    finally:
        workbook.close()


def read_month_grid(payload, *, source_identity, year, month, sheet=None):
    """Read the day grid of one month. Raises MonthGridStructureError when the file cannot say what its
    day cells are; a blank then has no standing at all, so nothing is read as work.

    `sheet` names the one worksheet to read. The hotel's workbook carries a tab per month, so a file that
    holds several months refuses on its own (`ambiguous_month_sheet`) and the caller that already knows
    which month it asked for names the tab here, instead of the reader picking one by position.
    """
    if not isinstance(source_identity, str) or not source_identity.strip() or len(source_identity) > 1000:
        raise ValueError('Explicit bounded source identity required.')
    if type(year) is not int or not 1900 <= year <= 9998:
        raise ValueError('Explicit source year required.')
    if type(month) is not int or not 1 <= month <= 12:
        raise ValueError('Explicit source month required.')
    if sheet is not None and (not isinstance(sheet, str) or not sheet.strip() or len(sheet) > 200):
        raise ValueError('Explicit bounded sheet name required.')
    days_in_month = _days_in_month(year, month)
    workbook = _open_workbook(payload)
    try:
        candidates, closest, named = [], None, False
        for worksheet in workbook.worksheets:
            if sheet is not None and worksheet.title != sheet:
                continue
            named = True
            rows = _sheet_rows(worksheet)
            found = _header_run(rows)
            if found is None:
                continue
            header_index, day_start, length = found
            if length == days_in_month:
                candidates.append((worksheet.title, rows, header_index, day_start))
            elif closest is None or length > closest[1]:
                closest = (worksheet.title, length, days_in_month)
        if not named:
            raise MonthGridStructureError(
                'sheet_not_found', 'مفيش شيت في الملف بالاسم المطلوب', sheet=sheet)
        if not candidates:
            if closest is not None:
                raise MonthGridStructureError(
                    'day_column_count_mismatch',
                    'عدد أعمدة الأيام في الشيت مش مطابق لعدد أيام الشهر',
                    found=closest[1], expected=closest[2], sheet=closest[0])
            raise MonthGridStructureError(
                'day_header_not_found', 'مفيش صف رأس فيه أرقام الأيام بالترتيب')
        if len(candidates) > 1:
            raise MonthGridStructureError(
                'ambiguous_month_sheet', 'أكتر من شيت فيه نفس أعمدة الأيام',
                sheets=tuple(name for name, *_ in candidates))
        sheet, rows, header_index, day_start = candidates[0]
        header = [cell.value for cell in rows[header_index]]
        code_column, name_column = _identity_columns(header, day_start)
        # A sheet may carry only names. A unique exact name still identifies its employee, and the row is
        # marked `missing_employee_code`; what cannot be identified at all is refused, never guessed.
        if code_column is None and name_column is None:
            raise MonthGridStructureError(
                'identity_columns_not_found', 'مفيش عمود كود ولا عمود اسم قبل أعمدة الأيام')
        last_day_column = day_start + days_in_month - 1
        # A column that carries on the day sequence past the month's last day is a sheet built for a
        # longer month, so its day columns do not line up with this month's dates: refused, not trimmed.
        extra, expected_next = [], days_in_month + 1
        for index in range(last_day_column + 1, len(header)):
            if _day_number(header[index]) != expected_next:
                continue
            extra.append(get_column_letter(index + 1))
            expected_next += 1
        if extra:
            raise MonthGridStructureError(
                'extra_day_column', 'فيه عمود زيادة بيدّعي إنه يوم بعد آخر يوم في الشهر',
                columns=tuple(extra))
        source_rows, cell_count = [], 0
        for offset, row in enumerate(rows[header_index + 1:], start=header_index + 2):
            values = [cell.value for cell in row]
            code_value = (_text(values[code_column])
                          if code_column is not None and code_column < len(values) else None)
            name_value = (_text(values[name_column])
                          if name_column is not None and name_column < len(values) else None)
            if code_value is None and name_value is None:
                continue
            if normalize(code_value) in TOTAL_LABELS or normalize(name_value) in TOTAL_LABELS:
                break
            day_columns_present = tuple(_present(row[column]) if column < len(row) else False
                                        for column in range(day_start, day_start + days_in_month))
            day_values = tuple(values[index] if index < len(values) else None
                               for index in range(day_start, day_start + days_in_month))
            cell_count += days_in_month
            if cell_count > MAX_CELLS:
                raise MonthGridStructureError(
                    'file_bounds_exceeded', 'الشيت أكبر من الحد المسموح لعدد الخانات')
            source_rows.append(SourceRow(offset, code_value, name_value, day_values,
                                         day_columns_present, all(day_columns_present)))
        if not source_rows:
            raise MonthGridStructureError('no_employee_rows', 'مفيش صفوف موظفين تحت صف الأيام')
        count_columns = tuple(range(last_day_column + 1, len(header)))
        return MonthGridEvidence(source_identity, sha256(payload).hexdigest(), payload, year, month, sheet,
                                 header_index + 1, tuple(range(day_start, last_day_column + 1)),
                                 code_column, name_column, count_columns, tuple(source_rows))
    finally:
        workbook.close()


def _day_code(value):
    """The letter a day cell holds, or (None, reason). A blank cell is not a code."""
    if value is None:
        return None, None
    if isinstance(value, str) and not value.strip():
        return None, None
    text = normalize(value).upper()
    if text in GRID_CODES:
        return text, None
    return None, 'unknown_day_code'


def _row_is_all_missing_evidence(row):
    """A row the sheet never wrote: every one of its days is missing evidence. A row with one unknown letter
    is not this row, and counting it here would dress a single cell's defect as the sheet's."""
    return bool(row.days) and all(day.reason == 'row_incomplete' for day in row.days)


def _sheet_defect_share(incomplete, total):
    """Four rows in five, and never from a single row: one employee's short row is his row's defect, and
    calling it the sheet's would hide the row that needs fixing."""
    if total < 2:
        return False
    return incomplete / total >= 0.8


def _sheet_diagnosis(rows):
    """The sheet's own defect, when almost every row is missing evidence for the same reason: its rows do
    not reach the last day column, so the count columns at the end are empty or the rows were never
    extended or coloured past the last day."""
    total = len(rows)
    incomplete = sum(1 for row in rows if _row_is_all_missing_evidence(row))
    if not _sheet_defect_share(incomplete, total):
        return None
    return SheetDiagnosis('sheet_not_extended_to_last_day',
                          'الشيت مش واصل لآخر عمود يوم: الصفوف مش ممتدة أو مش محدّدة لآخر عمود، أو أعمدة '
                          'العدّ في آخر الشيت فاضية. مدّد الصفوف لآخر عمود يوم أو املأ أعمدة العدّ، وبعدها '
                          'استورد الملف تاني.',
                          incomplete, total)


def _name_agrees(employee, row):
    """The name the sheet writes beside the code. A mismatch is a note, not a refusal: the code is the strong
    identifier, but the sheet saying one thing and the directory another is exactly what a reviewer must see."""
    if not row.name_value or not employee.name:
        return True
    return normalize(row.name_value) == normalize(employee.name)


def _match_employee(row, by_code, by_name, row_codes):
    """The one employee a sheet row names, or (None, reason, row issues). Exact codes first, then an exact
    name that only one employee carries; never a near match."""
    row_issues = []
    candidates = by_code.get(canonical_key(row.code_value), []) if row.code_value else []
    if not row.code_value:
        row_issues.append('missing_employee_code')
    if len(candidates) > 1:
        return None, 'ambiguous_employee', tuple(row_issues)
    if not candidates:
        named = by_name.get(normalize(row.name_value), []) if row.name_value else []
        if len(named) > 1:
            return None, 'ambiguous_employee', tuple(row_issues)
        if not named:
            return None, 'unknown_employee', tuple(row_issues)
        candidates = named
    employee = candidates[0]
    if row.code_value and row_codes.get(canonical_key(row.code_value), 0) > 1:
        return None, 'duplicate_employee_row', tuple(row_issues)
    if not _name_agrees(employee, row):
        row_issues.append('name_mismatch')
    return employee, None, tuple(row_issues)


def resolve_month_grid(evidence, *, employees):
    """Give every employee every day of the month one of three outcomes: a letter, worked, or missing
    evidence with its reason. Only a known employee inside his service period, in a row that carries the
    whole day block, can have a blank read as a working day."""
    if not isinstance(evidence, MonthGridEvidence):
        raise TypeError('Preserved month grid evidence required.')
    employees = list(employees)
    by_code, by_name = {}, {}
    for employee in employees:
        if not isinstance(employee, GridEmployee):
            raise TypeError('GridEmployee directory entries required.')
        if employee.code:
            by_code.setdefault(canonical_key(employee.code), []).append(employee)
        if employee.name:
            by_name.setdefault(normalize(employee.name), []).append(employee)
    row_codes = {}
    for row in evidence.rows:
        if row.code_value:
            row_codes.setdefault(canonical_key(row.code_value), 0)
            row_codes[canonical_key(row.code_value)] += 1
    resolved, issues = [], []
    for row in evidence.rows:
        employee, reason, row_issues = _match_employee(row, by_code, by_name, row_codes)
        days = []
        for offset, raw in enumerate(row.day_values):
            column = evidence.day_columns[offset]
            work_date = date(evidence.year, evidence.month, offset + 1)
            coordinate = f'{get_column_letter(column + 1)}{row.sheet_row}'
            code, code_reason = _day_code(raw)
            raw_text = None if raw is None else str(raw)
            if employee is None:
                days.append(DayOutcome(None, work_date, 'insufficient', None, reason, coordinate, raw_text))
                continue
            if isinstance(raw, str) and raw.strip().startswith('='):
                days.append(DayOutcome(employee.employee_id, work_date, 'insufficient', None,
                                       'formula_in_day_cell', coordinate, raw_text))
                continue
            if code_reason is not None:
                days.append(DayOutcome(employee.employee_id, work_date, 'insufficient', None,
                                       code_reason, coordinate, raw_text))
                continue
            if not _row_carries_day_block(row):
                days.append(DayOutcome(employee.employee_id, work_date, 'insufficient', None,
                                       'row_incomplete', coordinate, raw_text))
                continue
            if not _hire_date_known(employee):
                days.append(DayOutcome(employee.employee_id, work_date, 'insufficient', None,
                                       'hire_date_unknown', coordinate, raw_text))
                continue
            if not _inside_service(employee, work_date):
                # Known, not unknown: the register fixes the service period, so a blank day there is settled
                # at no work and blocks nothing. A letter on a day he was not employed contradicts the
                # register — that one is worth a review, so it blocks (10 Dec 2026).
                status = 'insufficient' if code else 'outside_service'
                reason = 'outside_service_with_code' if code else 'outside_service'
                days.append(DayOutcome(employee.employee_id, work_date, status, None, reason, coordinate,
                                       raw_text))
                continue
            status = 'code' if code else 'worked'
            days.append(DayOutcome(employee.employee_id, work_date, status, code, None, coordinate, raw_text))
        resolved.append(ResolvedEmployeeRow(
            employee.employee_id if employee else None, row.code_value, row.name_value, row.sheet_row,
            tuple(days), tuple(row_issues)))
        issues.extend(f'{row.sheet_row}:{issue}' for issue in row_issues)
    diagnosis = _sheet_diagnosis(tuple(resolved))
    if diagnosis is not None:
        issues.append(f'sheet:{diagnosis.code}')
    return MonthGridResolution(evidence.source_sha256, evidence.sheet, tuple(resolved), tuple(issues),
                               diagnosis)
