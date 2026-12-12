"""Wire the hotel's monthly attendance register into the attendance import path.

The owner's real file is one sheet per month: a header row of day numbers, a code and a name column, one
letter or a blank per employee per day, and the count columns at the end. The punch importer
(`app.attendance_import.py`) reads two punch shapes and refused this file with `attendance_headers_not_found`
- a sentence about a different file. This module decides, from the file's own shape, which reader reads an
upload, and reads the monthly register with `app.attendance_month_grid`.

Nothing here writes. The reader settles every day of the month as a letter, a working day, or missing
evidence with its reason, and the screen shows that verdict. Turning a blank cell into a stored working day
with no punch is a separate decision and a separate path (docs/OPEN_ITEMS.md, 10 Dec 2026), so the wiring
stops at the verdict: the file is read, nothing is stored, nothing is approved.

The month is the caller's to state. The reader never infers it from a file name, and this module does not
either: a month it was not told is a refusal, not a guess. When the workbook carries a tab per month, the one
tab named for the month the caller chose is the tab that is read - a sheet called "ديسمبر" in a file uploaded
as December is corroboration, not an inference - and a file where no tab names that month is refused with the
sheet names instead of one being picked by position.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from app.attendance_month_grid import (
    GridEmployee,
    MonthGridStructureError,
    read_month_grid,
    resolve_month_grid,
    scan_month_grid,
)
from app.legacy_department_evidence import month_from_sheet_name
from app.models import Employee, EmployeeServicePeriod

# A year written inside a sheet name ("Jan 2025", "يناير 2026"). A tab that names a different year is not the
# month the caller asked for, whatever its month name says: the 2026 load is exactly where that would slip.
_YEAR_IN_NAME = re.compile(r'(?<!\d)(?:19|20)\d{2}(?!\d)')
# A month written as a number beside a four-digit year, in either order and with the separators a person uses:
# "10-2026", "2026-10", "11/2026", "11.2026". A tab named this way states its month as plainly as "أكتوبر" does, and
# reading it as the chosen month counted October's numbers on November (13 Dec 2026). A number that is not 1..12 is
# not a month, and a name with no four-digit year ("Sheet1") still says nothing about the month.
_MONTH_THEN_YEAR = re.compile(r'(?<![\w])(\d{1,2})\s*[-/._]\s*((?:19|20)\d{2})(?!\d)')
_YEAR_THEN_MONTH = re.compile(r'(?<![\w])((?:19|20)\d{2})\s*[-/._]\s*(\d{1,2})(?!\d)')
# A period can also be written with a space between the two numbers ("10 2026"), but a space is how a sheet's own
# numbering reads too: "Sheet 1 2026" is a sheet number and a year, "أسبوع 12 2026" is a week, and neither is a month.
# So the spaced form counts only when the whole name, with its edges trimmed, is the two numbers and nothing else.
_SPACED_MONTH_FIRST = re.compile(r'^(\d{1,2})\s+((?:19|20)\d{2})$')
_SPACED_YEAR_FIRST = re.compile(r'^((?:19|20)\d{2})\s+(\d{1,2})$')

# Refusals this module owns. A sentence is the whole message: the code travels beside it for the tests.
MONTH_NOT_NAMED = 'حدد شهر الشيت وسنته قبل الرفع: القارئ مش بيستنتج الشهر من الملف.'
SHEET_NOT_NAMED_FOR_MONTH = ('الشيت فيه أكتر من شهر بنفس عدد أعمدة الأيام، ومفيش شيت باسم الشهر اللي اخترته. '
                             'ارفع شيت الشهر لوحده أو سمّي الشيت باسم الشهر.')
# One sheet, and its own name states another month or another year than the one the caller chose. The register is
# read for the month the caller states, so this is a refusal and not a warning: the numbers in the file are that
# other month's, and counting them on this month is a payroll error, not a reading preference (12 Dec 2026).
SHEET_NAMED_ANOTHER_MONTH = ('اسم الشيت بيقول شهر أو سنة غير اللي اخترته، والأرقام اللي جوّه بتاعة الشهر اللي اسمه. '
                            'اختر الشهر اللي اسم الشيت بيقوله، أو ارفع شيت الشهر اللي انت عايزه.')
# More than one tab names the month asked for. The reader cannot tell which of them is the month, and picking one is
# the guess it exists to refuse; the sentence has to say that, not that no tab matched (13 Dec 2026).
SHEET_NAMED_MORE_THAN_ONCE = ('أكتر من تاب اسمه الشهر اللي اخترته، ومش هينفع أختار واحد منهم. '
                              'ارفع تاب الشهر المطلوب لوحده.')


def month_grid_shape(payload):
    """'grid' or 'other': whether this upload is the monthly register, decided by its own header rows.

    The file name is not read. A workbook whose sheet carries a run of day numbers is the register, even when
    the run is the wrong length for the month: that is a defect of the register and the register's reader names
    it, while the punch importer's "headers not found" is a sentence about a file this is not. A file that is
    not an Excel workbook at all stays with the punch importer, which owns its own decode refusal.
    """
    try:
        scanned = scan_month_grid(payload)
    except MonthGridStructureError as exc:
        return 'other' if exc.reason == 'invalid_container' else 'grid'
    return 'grid' if any(length >= 2 for _sheet, length in scanned) else 'other'


def employee_directory(db):
    """The register's employees as the reader needs them: code, name, hire date and last recorded service end.

    The end date is the last recorded end of any service period, the same reading
    `app.department_workbook_projection` uses, and an employee whose periods are all open has none.
    """
    employees = db.scalars(
        select(Employee).where(Employee.status != 'incomplete').order_by(Employee.id)).all()
    ends = {}
    for employee_id, end in db.execute(
            select(EmployeeServicePeriod.employee_id, EmployeeServicePeriod.end_date)).all():
        if end is not None and (employee_id not in ends or end > ends[employee_id]):
            ends[employee_id] = end
    return tuple(GridEmployee(employee.id, employee.code, employee.full_name, employee.hire_date, ends.get(employee.id))
                 for employee in employees)


def matching_sheets(names, year, month):
    """Every sheet whose own name states the month and year the caller asked for, in the workbook's order."""
    matched = []
    for name in names:
        numbered = numbered_month_in_name(name)
        if numbered is not None:
            if numbered == (month, year):
                matched.append(name)
            continue
        if month_from_sheet_name(name) != month:
            continue
        years = {int(found.group(0)) for found in _YEAR_IN_NAME.finditer(str(name))}
        if years and year not in years:
            continue
        matched.append(name)
    return matched


def sheet_for_month(names, year, month):
    """The one sheet in the workbook that names the month the caller asked for, or None.

    None is the answer for no match and for two matches alike: a file that names the same month twice cannot
    say which tab is the month, and picking the first one is the guess this reader exists to refuse.
    """
    matched = matching_sheets(names, year, month)
    return matched[0] if len(matched) == 1 else None


def sheet_names(payload):
    """Every sheet title in the upload, in order, without reading a day of it."""
    return tuple(name for name, _length in scan_month_grid(payload))


def numbered_month_in_name(name):
    """(month, year) when the sheet's own name states the month as a number beside a four-digit year, else None."""
    text = str(name)
    whole = text.strip()
    for pattern, month_first in ((_SPACED_MONTH_FIRST, True), (_SPACED_YEAR_FIRST, False)):
        found = pattern.match(whole)
        if found is None:
            continue
        first, second = int(found.group(1)), int(found.group(2))
        month_number, year_number = (first, second) if month_first else (second, first)
        if 1 <= month_number <= 12:
            return month_number, year_number
    for pattern, month_first in ((_MONTH_THEN_YEAR, True), (_YEAR_THEN_MONTH, False)):
        for found in pattern.finditer(text):
            first, second = int(found.group(1)), int(found.group(2))
            month_number, year_number = (first, second) if month_first else (second, first)
            if 1 <= month_number <= 12:
                return month_number, year_number
    return None


def named_another_month(name, year, month):
    """Whether one sheet's own title states a month or a year other than the one the caller chose.

    A title that names neither ("Sheet1") says nothing and is not a refusal. A title that names the same month and
    year corroborates the caller. A title that names another month, or another year, is refused: the file is that
    month's register and its numbers must not be counted on this one.
    """
    numbered = numbered_month_in_name(name)
    if numbered is not None:
        return numbered != (month, year)
    named_month = month_from_sheet_name(name)
    years = {int(found.group(0)) for found in _YEAR_IN_NAME.finditer(str(name))}
    if named_month is None and not years:
        return False
    if named_month is not None and named_month != month:
        return True
    return bool(years) and year not in years


def _read_grid(payload, source_identity, year, month):
    """Read the month, naming the one sheet that carries it when the workbook holds several months."""
    try:
        return read_month_grid(payload, source_identity=source_identity, year=year, month=month)
    except MonthGridStructureError as exc:
        if exc.reason != 'ambiguous_month_sheet':
            raise
        chosen = sheet_for_month(exc.details.get('sheets', ()), year, month)
        if chosen is None:
            raise
        return read_month_grid(payload, source_identity=source_identity, year=year, month=month, sheet=chosen)


def _refused(code, sentence, **extra):
    view = {'verdict': 'refused', 'refusal_code': code, 'refusal': sentence, 'sheet': None,
            'year': extra.pop('year', None), 'month': extra.pop('month', None), 'day_count': 0,
            'month_start': None, 'employees': [], 'row_count': 0, 'worked_days': 0, 'insufficient_days': 0,
            'outside_service_days': 0, 'outside_service_employees': 0, 'diagnosis': None, 'issues': ()}
    if view['year'] is not None and view['month'] is not None:
        view['month_start'] = date(view['year'], view['month'], 1)
    view.update(extra)
    return view


def _review_groups(row, reasons):
    """The days a row needs a reason for, grouped by that reason so the screen says it once with the days.

    A sheet whose rows stop before the last day column produced thirty-one identical lines per employee, and
    the reader of that screen could not tell the row's defect from the month's. The grouping changes what is
    shown, never what was decided: every day in a group is still missing evidence.
    """
    grouped = {}
    for day in row.days:
        if not day.blocks_import:
            continue
        grouped.setdefault(day.reason, []).append(day)
    return tuple({'reason': reasons.get(reason, reason),
                  'days': tuple(day.work_date.day for day in days),
                  'cells': tuple(day.coordinate for day in days)}
                 for reason, days in grouped.items())


def build_grid_view(db, payload, *, source_identity, year=None, month=None):
    """Read one upload and return what the screen draws. Raises nothing for a defective file: the refusal is
    part of the answer, so the person sees the reason instead of an error page."""
    from app.attendance_month_grid import REASONS

    if year is None or month is None:
        return _refused('month_not_named', MONTH_NOT_NAMED, year=year, month=month)
    try:
        titles = sheet_names(payload)
    except MonthGridStructureError:
        titles = ()
    if len(titles) == 1 and named_another_month(titles[0], year, month):
        return _refused('sheet_named_another_month', SHEET_NAMED_ANOTHER_MONTH, year=year, month=month,
                        sheet=titles[0])
    try:
        evidence = _read_grid(payload, source_identity, year, month)
    except MonthGridStructureError as exc:
        if exc.reason == 'ambiguous_month_sheet':
            sheets = tuple(exc.details.get('sheets', ()))
            matched = matching_sheets(sheets, year, month)
            if len(matched) >= 2:
                return _refused('sheet_named_more_than_once', SHEET_NAMED_MORE_THAN_ONCE, year=year, month=month,
                                issues=tuple(matched))
            return _refused('ambiguous_month_sheet', SHEET_NOT_NAMED_FOR_MONTH, year=year, month=month,
                            issues=sheets)
        return _refused(exc.reason, str(exc).split(': ', 1)[-1], year=year, month=month)
    resolution = resolve_month_grid(evidence, employees=employee_directory(db))
    employees = tuple({
        'code': row.source_code,
        'name': row.source_name,
        'sheet_row': row.sheet_row,
        'worked_days': row.worked_days,
        'code_counts': row.code_counts,
        'review_days': row.insufficient_days,
        'outside_service_days': row.outside_service_days,
        'review_groups': _review_groups(row, REASONS),
        'notes': tuple(REASONS.get(issue, issue) for issue in row.issues),
    } for row in resolution.rows)
    return {
        'verdict': 'importable' if resolution.importable else 'refused',
        'refusal_code': resolution.diagnosis.code if resolution.diagnosis is not None else None,
        'refusal': None,
        'sheet': resolution.sheet,
        'year': year,
        'month': month,
        'month_start': date(year, month, 1),
        'day_count': len(evidence.day_columns),
        'employees': employees,
        'row_count': len(employees),
        'worked_days': sum(row.worked_days for row in resolution.rows),
        'insufficient_days': sum(row.insufficient_days for row in resolution.rows),
        'outside_service_days': resolution.outside_service_days,
        'outside_service_employees': resolution.outside_service_employees,
        'diagnosis': resolution.diagnosis.sentence if resolution.diagnosis is not None else None,
        'issues': resolution.issues,
    }
