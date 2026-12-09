"""Read-only legacy department evidence. No DB matching or balance authority.

Returns original bytes for private preservation, hashes, exact raw cells and
quality issues. Caller must preserve the returned bundle before presenting a
review. Does not evaluate formulas, follow links or import historical records.
"""
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')

# A hotel file names its month tabs the way its author felt like naming them: "Jan", "January", "Jan 2025",
# "jan-25", "يناير". The import used to require the exact abbreviation, so a file with readable month names came in
# with zero day cells and twelve "missing sheet" notes, or with one month matched and eleven silently lost
# (reviewer on 19946d3, 9 Dec 2026). One table, one normalizer, so the whole matching rule is testable.
_MONTH_WORDS = {
    'jan': 1, 'january': 1, 'يناير': 1,
    'feb': 2, 'february': 2, 'فبراير': 2,
    'mar': 3, 'march': 3, 'مارس': 3,
    'apr': 4, 'april': 4, 'أبريل': 4, 'ابريل': 4,
    'may': 5, 'مايو': 5,
    'jun': 6, 'june': 6, 'يونيو': 6, 'يونيه': 6,
    'jul': 7, 'july': 7, 'يوليو': 7, 'يوليه': 7,
    'aug': 8, 'august': 8, 'أغسطس': 8, 'اغسطس': 8,
    'sep': 9, 'sept': 9, 'september': 9, 'سبتمبر': 9,
    'oct': 10, 'october': 10, 'أكتوبر': 10, 'اكتوبر': 10,
    'nov': 11, 'november': 11, 'نوفمبر': 11,
    'dec': 12, 'december': 12, 'ديسمبر': 12,
}


def month_from_sheet_name(name):
    """The month a sheet name stands for (1-12), or None when the name names no month.

    Accepts the abbreviation or the full name in either language, any case, with or without a year: "Jan",
    "January", "Jan 2025", "jan-25", "يناير", "يناير 2025".
    """
    if not isinstance(name, str):
        return None
    text = name.strip().lower()
    if not text:
        return None
    text = re.sub(r'[\s\-_./]*\d{2,4}\s*$', '', text).strip()
    text = text.strip(' -_./')
    return _MONTH_WORDS.get(text)


@dataclass(frozen=True)
class LegacyDepartmentEvidence:
    source_identity: str
    source_sha256: str
    original_bytes: bytes
    employees: tuple[dict, ...]
    days: tuple[dict, ...]
    issues: tuple[dict, ...]


class MissingMonthSheets(ValueError):
    """The workbook does not carry a sheet for all twelve months.

    The facts travel with the exception because the route has to tell the user which months are missing and which
    sheets the file really carries; a bare ValueError left it showing one generic sentence (independent reviewer
    through Main, 9 Dec 2026).
    """

    def __init__(self, missing, found):
        self.missing = tuple(missing)
        self.found = tuple(found)
        super().__init__('All twelve month sheets are required; missing '
                         + ', '.join(MONTHS[month - 1] for month in self.missing)
                         + '. Sheet names found: ' + ', '.join(repr(name) for name in self.found))


class AmbiguousMonthSheets(ValueError):
    """Two sheets claim the same month, so the file cannot say which one is the month."""

    def __init__(self, collisions):
        self.collisions = tuple(collisions)
        super().__init__('Ambiguous month sheets: ' + '; '.join(
            f'{MONTHS[month - 1]} is both {first!r} and {second!r}'
            for month, first, second in self.collisions))


def parse_legacy_department(payload: bytes, *, source_identity: str, year: int) -> LegacyDepartmentEvidence:
    if not isinstance(payload, bytes) or not 1 <= len(payload) <= 10_000_000:
        raise ValueError('Bounded original source bytes required.')
    if not isinstance(source_identity, str) or not source_identity.strip() or len(source_identity) > 1000:
        raise ValueError('Explicit bounded source identity required.')
    if type(year) is not int or not 1900 <= year <= 9998:
        raise ValueError('Explicit source year required.')
    try:
        with ZipFile(BytesIO(payload)) as container:
            members = container.infolist()
            if len(members) > 3000 or sum(m.file_size for m in members) > 60_000_000:
                raise ValueError('Source workbook container exceeds bound.')
            names = [m.filename for m in members]
            if len(set(names)) != len(names) or any('vbaproject' in n.lower() for n in names):
                raise ValueError('Ambiguous or macro-bearing source workbook refused.')
        wb = load_workbook(BytesIO(payload), read_only=True, data_only=False, keep_links=False)
    except BadZipFile as exc:
        raise ValueError('Invalid source workbook container.') from exc
    employees = []; days = []; issues = []
    def issue(code, sheet, cell):
        issues.append({'code': code, 'sheet': sheet, 'cell': cell})
    def raw(cell):
        value = cell.value
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        return value
    def identity(value):
        if type(value) is int and value > 0:
            return str(value)
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None
    def parsed_date(cell):
        value = cell.value
        if isinstance(value, datetime): return value.date()
        if type(value) is date: return value
        if isinstance(value, str) and re.fullmatch(r'\d{1,2}/\d{1,2}/\d{4}', value.strip()):
            try:
                d, m, y = map(int, value.strip().split('/'))
                return date(y, m, d)
            except ValueError:
                pass
        return None
    def sheet_rows(ws):
        """Every row of one sheet, read in a single pass, with the bound enforced on what the sheet holds.

        Two defects of 9 Dec 2026 live here. A read_only workbook with no <dimension> element reports max_row None, so
        the old bound compared None with 2000 and the import died on a file Excel opens happily (LEGACY-1). And every
        ws.cell(row, column) call on a read_only sheet walks the sheet from its first row: a 1,000-row month sheet cost
        4,990 calls and 107 seconds, times twelve months (LEGACY-2). One pass gives the values, the coordinates and the
        cell types together.
        """
        rows = []
        for index, row in enumerate(ws.iter_rows()):
            if index >= 2000 or len(row) > 60:
                raise ValueError('Legacy source dimensions exceed bound.')
            rows.append(list(row))
        return rows

    def at(rows, row_number, column):
        """The cell at a 1-based position, or None when the sheet is narrower or shorter than that."""
        row = rows[row_number - 1] if 0 < row_number <= len(rows) else []
        return row[column - 1] if 0 < column <= len(row) else None

    def coordinate(row_number, column):
        return f'{get_column_letter(column)}{row_number}'

    def cell_at(cell, row_number, column):
        """A cell's own coordinate, or the computed one: a read-only sheet yields EmptyCell for a blank, which carries
        neither a coordinate nor a cell type."""
        return getattr(cell, 'coordinate', None) or coordinate(row_number, column)

    try:
        if 'Employee_List' not in wb.sheetnames:
            raise ValueError('Employee_List source sheet required.')
        for ws in wb:
            # Cheap when the writer stored a <dimension>; the pass below is the authority either way.
            if (ws.max_row or 0) > 2000 or (ws.max_column or 0) > 60:
                raise ValueError('Legacy source dimensions exceed bound.')
        ws = wb['Employee_List']
        employee_rows = sheet_rows(ws)
        # A workbook that is empty, or carries nothing but a header, is a refused file with a readable message,
        # not an IndexError behind a server error (reviewer, 9 Dec 2026).
        if len(employee_rows) < 2:
            raise ValueError('Recognized employee source headers required.')
        headers = {str(cell.value).strip(): index for index, cell in enumerate(employee_rows[1], start=1) if cell.value is not None}
        if any(h not in headers for h in ('ID', 'Name', 'Hiring Date')):
            raise ValueError('Recognized employee source headers required.')
        seen = {}; names = {}
        for row in range(3, len(employee_rows) + 1):
            id_cell = at(employee_rows, row, headers['ID']); name_cell = at(employee_rows, row, headers['Name'])
            id_value = id_cell.value if id_cell is not None else None
            name_value = name_cell.value if name_cell is not None else None
            if id_value is None and name_value is None: continue
            code = identity(id_value)
            name = name_value.strip() if isinstance(name_value, str) else None
            hire_cell = at(employee_rows, row, headers['Hiring Date'])
            hire = parsed_date(hire_cell) if hire_cell is not None else None
            end_cell = at(employee_rows, row, headers['End Work']) if 'End Work' in headers else None
            end = parsed_date(end_cell) if end_cell is not None else None
            id_at = cell_at(id_cell, row, headers['ID'])
            name_at = cell_at(name_cell, row, headers['Name'])
            hire_at = cell_at(hire_cell, row, headers['Hiring Date'])
            # The End Work column is optional: a sheet without it is a normal file, not a KeyError (reviewer,
            # 9 Dec 2026).
            end_at = cell_at(end_cell, row, headers.get('End Work', 1))
            if code is None: issue('missing_employee_code', ws.title, id_at)
            elif code in seen: issue('duplicate_employee_code', ws.title, id_at)
            if name is None: issue('missing_employee_name', ws.title, name_at)
            elif name in names: issue('duplicate_employee_name', ws.title, name_at)
            if hire is None: issue('missing_or_invalid_hire_date', ws.title, hire_at)
            if end_cell is not None and end_cell.value is not None and end is None:
                issue('invalid_end_work_date', ws.title, end_at)
            if hire and end and end < hire: issue('end_before_hire', ws.title, end_at)
            entry = {'source_code': code, 'source_name': name, 'hire_date': hire, 'end_work_date': end,
                     'sheet': ws.title, 'row': row, 'raw_id': raw(id_cell) if id_cell is not None else None,
                     'raw_name': raw(name_cell) if name_cell is not None else None,
                     'raw_hire_date': raw(hire_cell) if hire_cell is not None else None,
                     'raw_end_work_date': raw(end_cell) if end_cell is not None else None}
            employees.append(entry)
            if code is not None: seen.setdefault(code, entry)
            if name is not None: names[name] = row
        # A file whose Employee_List holds a header and nothing else imports nothing; say so plainly instead of
        # presenting an empty review (reviewer, 9 Dec 2026).
        if not employees:
            raise ValueError('Employee_List carries no employees.')
        # Twelve months or nothing. A partial import that keeps one month and drops eleven looks like data and is
        # not, so the file is refused with the names it actually carries (reviewer on 19946d3, 9 Dec 2026).
        matched_months = {}
        collisions = []
        for candidate in wb.sheetnames:
            month = month_from_sheet_name(candidate)
            if month is None:
                continue
            if month in matched_months:
                collisions.append((month, matched_months[month], candidate))
            else:
                matched_months[month] = candidate
        if collisions:
            raise AmbiguousMonthSheets(collisions)
        lost = [month for month in range(1, 13) if month not in matched_months]
        if lost:
            raise MissingMonthSheets(lost, wb.sheetnames)
        for month, _canonical in enumerate(MONTHS, 1):
            sheet = matched_months[month]
            ws = wb[sheet]
            month_rows = sheet_rows(ws)
            title_cell = at(month_rows, 1, 1)
            title = str(title_cell.value if title_cell is not None else '')
            if str(year) not in title: issue('source_year_not_confirmed_by_title', sheet, 'A1')
            n = monthrange(year, month)[1]
            head = month_rows[1] if len(month_rows) > 1 else []
            head_at = lambda column: head[column - 1].value if column <= len(head) else None
            if head_at(1) != 'ID' or head_at(2) != 'Name' or any(head_at(d + 2) != d for d in range(1, n + 1)):
                raise ValueError('Recognized explicit month day headers required.')
            monthly_ids = set()
            for row in range(3, len(month_rows) + 1):
                id_cell = at(month_rows, row, 1); name_cell = at(month_rows, row, 2)
                id_value = id_cell.value if id_cell is not None else None
                name_value = name_cell.value if name_cell is not None else None
                if str(id_value).strip().upper() == 'TOTAL': break
                if id_value is None and name_value is None: continue
                id_at = cell_at(id_cell, row, 1)
                name_at = cell_at(name_cell, row, 2)
                code = identity(id_value)
                if code is None: issue('missing_month_employee_code', sheet, id_at); continue
                if code in monthly_ids: issue('duplicate_month_employee_code', sheet, id_at)
                monthly_ids.add(code)
                employee = seen.get(code)
                if employee is None: issue('month_identity_not_in_employee_list', sheet, id_at)
                elif name_value != employee['source_name']: issue('month_employee_name_mismatch', sheet, name_at)
                for d in range(1, n+1):
                    cell = at(month_rows, row, d + 2)
                    value = cell.value if cell is not None else None
                    day = date(year, month, d)
                    day_at = cell_at(cell, row, d + 2)
                    normalized = value.strip().upper() if isinstance(value, str) else value
                    recognized = normalized if normalized in ('P', 'A', 'S', 'U', 'H', 'W', '—') else None
                    if getattr(cell, 'data_type', None) == 'f':
                        issue('formula_in_day_cell', sheet, day_at); recognized = None
                    elif value is not None and recognized is None and normalized != '':
                        issue('unknown_day_code', sheet, day_at)
                    # Blanks remain unknown, not presence or absence.
                    if employee and employee['hire_date']:
                        outside = day < employee['hire_date'] or (employee['end_work_date'] and day > employee['end_work_date'])
                        if outside and recognized not in (None, '—'): issue('day_code_outside_service', sheet, day_at)
                        if not outside and recognized == '—': issue('outside_marker_during_service', sheet, day_at)
                    days.append({'source_code': code, 'work_date': day,
                                 'raw_value': raw(cell) if cell is not None else None,
                                 'code': recognized, 'sheet': sheet, 'cell': day_at})
        if not days:
            raise ValueError('No day cells were read from the month sheets, so the file carries no attendance to '
                             'import.')
        # Twelve month sheets with the employees present and every day cell empty read as 1,095 days and zero codes and
        # were accepted, so the refusal above only covered sheets empty of rows (independent reviewer through Main,
        # 9 Dec 2026). A file with no day code in it is not data, whatever leaves the cells blank.
        if not any(day['code'] is not None for day in days):
            raise ValueError('No day codes were read from the month sheets, so the file carries no attendance to '
                             'import.')
        return LegacyDepartmentEvidence(source_identity, sha256(payload).hexdigest(), payload,
                                        tuple(employees), tuple(days), tuple(issues))
    finally:
        wb.close()


@dataclass(frozen=True)
class LegacyImportReview:
    """Per-row review bundle for the later reviewed leave workbook import.

    Composes the exact identity matcher and the register day-code normalizer
    over one preserved legacy evidence bundle. Identity matching stays exact:
    no fuzzy, transliteration or first-row picks. P is the present mark
    settled for the department register layout (Mo, 2026-11-23 22:13:43);
    whether older legacy files use it is an assumption to confirm before
    import. A 'P' is normalized through the explicit-present path, never
    inferred from a blank. No persistence, import execution or balance effect.
    """
    source_sha256: str
    identities: tuple
    days: tuple
    unresolved_employees: tuple
    unresolved_days: tuple


def prepare_import_review(evidence: LegacyDepartmentEvidence, *, identities) -> LegacyImportReview:
    """Match parsed legacy rows against caller-supplied verified host identities."""
    from app.leave_identity_preview import preview_identity_match
    from app.leave_register_preview import normalize_register_code
    if not isinstance(evidence, LegacyDepartmentEvidence):
        raise TypeError('A preserved legacy evidence bundle is required.')
    matched = []
    unmatched_employees = []
    for row in evidence.employees:
        result = preview_identity_match(source_code=row['source_code'],
                                        source_name=row['source_name'], identities=identities)
        matched.append({'sheet': row['sheet'], 'row': row['row'],
                        'source_code': row['source_code'], 'source_name': row['source_name'],
                        'employee_id': result.employee_id, 'issue': result.issue})
        if result.employee_id is None:
            unmatched_employees.append((row['sheet'], row['row'], result.issue))
    days = []
    unresolved_days = []
    for day in evidence.days:
        code = day['code']
        if code == 'P':
            # P: present mark settled for the department register layout (Mo, 2026-11-23 22:13:43); legacy use is an assumption to confirm before import.
            normalized = normalize_register_code('', explicit_present=True)
        elif code is None:
            normalized = normalize_register_code(None)
        else:
            normalized = normalize_register_code(code)
        entry = {'source_code': day['source_code'], 'work_date': day['work_date'],
                 'sheet': day['sheet'], 'cell': day['cell'],
                 'host_code': normalized.code, 'issue': normalized.issue}
        days.append(entry)
        if normalized.issue is not None or normalized.code is None:
            unresolved_days.append((day['sheet'], day['cell'], normalized.issue or 'unknown_day_code'))
    return LegacyImportReview(evidence.source_sha256, tuple(matched), tuple(days),
                              tuple(unmatched_employees), tuple(unresolved_days))
