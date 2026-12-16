"""Parse the monthly Security roster from an Excel workbook."""
from datetime import date, datetime, time
from io import BytesIO
import re
import unicodedata

from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException


def _norm(value):
    text = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    return re.sub(r"\s+", " ", text)


def _cell_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m", "%d-%m"):
            try:
                parsed = datetime.strptime(raw, fmt)
                if fmt in ("%d/%m", "%d-%m"):
                    raise ValueError("date_without_year")
                return parsed.date()
            except ValueError:
                continue
    return None


_WESTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# The day column carries no header and the day name is never used for a calculation: every row is dated from its date
# cell. The weekday name is printed in the language of the exporting UI (app/security_month_workbook.WEEKDAYS), so all
# three vocabularies are recognized here and a day-name header can never be taken for an employee column.
_WEEKDAY_HEADERS = frozenset(_norm(name) for name in ("day", "اليوم", "星期", "星期几"))
_WEEKDAY_NAMES = frozenset(_norm(name) for name in (
    "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
    "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日",
))


def _cell_shift(value):
    if isinstance(value, datetime):
        return value.time().replace(second=0, microsecond=0)
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, (int, float)) and 0 <= value < 1:
        minutes = round(value * 24 * 60) % (24 * 60)
        return time(minutes // 60, minutes % 60)
    if isinstance(value, str):
        # Arabic-Indian and Persian digits are read like Western ones, as the attendance files already do.
        raw = value.strip().translate(_WESTERN_DIGITS)
        if raw.casefold() == "off":
            return "OFF"
        try:
            return time.fromisoformat(raw).replace(second=0, microsecond=0)
        except ValueError:
            return None
    return None


def _missing_days_in_the_grid(seen_dates, row_rows):
    """The days between the first and the last date a grid sheet carries that have no row, and the row that follows them.

    A grid sheet dates each row, so a day with no row is invisible: the reader cannot tell a deleted row from a month that
    is one day shorter. Naming the gap, and the row it left, is what makes the deletion visible (15 Dec 2026).
    """
    if len(seen_dates) < 2:
        return []
    ordered = sorted(seen_dates)
    missing = []
    day = ordered[0]
    while day <= ordered[-1]:
        if day not in seen_dates:
            following = next((other for other in ordered if other > day), None)
            missing.append((day, row_rows.get(following)))
        day = date.fromordinal(day.toordinal() + 1)
    return missing


def _file_month(guard_dates):
    """The (year, month) a one-sheet-per-guard file covers: the month most of its dated rows fall in.

    The reader is given no month of its own, and the sheets do not say one; the dates they carry are the evidence. A file
    that is a single day, or one with no dated rows at all, has no month to compare against and returns None.
    """
    counts = {}
    for dates in guard_dates.values():
        for work_date in dates:
            key = (work_date.year, work_date.month)
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    return max(sorted(counts), key=lambda key: counts[key])


def _nearest_row(row_of, guard_id, work_date, in_month):
    """The row in this guard's sheet where the missing date belongs: the next dated row, else the one before it.

    A date that is simply absent has no row of its own. Naming the row the guard's own sheet jumps over is what lets HR
    find the gap in the sheet rather than hunt for it.
    """
    later = [(day, row_of[(guard_id, day)]) for day in in_month
             if day > work_date and (guard_id, day) in row_of]
    if later:
        return min(later)[1]
    earlier = [(day, row_of[(guard_id, day)]) for day in in_month
               if day < work_date and (guard_id, day) in row_of]
    if earlier:
        return max(earlier)[1]
    return None


def _per_guard_sheets(workbook, aliases, sheet_name=None):
    """The month file that carries one sheet per guard, or None when the file is the older single grid.

    The shape is read from the file, not from a version number: a sheet whose header row holds exactly one known guard
    name and one date column is a one-guard sheet, and the file is that layout when every known guard has one such sheet
    and no sheet holds two of them. Anything else falls through to the grid reader, so a month file exported before the
    layout changed still imports (15 Dec 2026).
    """
    sheets = [workbook[sheet_name]] if sheet_name else workbook.worksheets
    found = {}
    rows = {}
    row_of = {}
    guard_dates = {}
    issues = []
    for sheet in sheets:
        header_row = None
        guard_column = None
        guard_id = None
        date_column = None
        for row_idx, row in enumerate(sheet.iter_rows(values_only=True), start=1):
            normalized = [_norm(value) for value in row]
            guard_positions = [(idx, aliases[alias]) for idx, alias in enumerate(normalized) if alias in aliases]
            date_candidates = [idx for idx, value in enumerate(normalized)
                               if value in {"date", "day", "التاريخ", "اليوم", "日期"}]
            if len(date_candidates) > 1:
                # A day-name header beside the date header is not a second date column, the same rule the grid reader
                # applies: the date header wins and the weekday stays unused.
                preferred = [idx for idx in date_candidates if normalized[idx] not in _WEEKDAY_HEADERS]
                if len(preferred) == 1:
                    date_candidates = preferred
            if len(guard_positions) == 1 and len(date_candidates) == 1:
                guard_column, guard_id = guard_positions[0]
                date_column = date_candidates[0]
                header_row = row_idx
                break
            if len(guard_positions) > 1:
                return None
        if header_row is None:
            continue
        if guard_id in found:
            # The same guard on two sheets is ambiguous: which of them is the roster? The grid reader says so too.
            return None
        found[guard_id] = sheet.title
        seen = set()
        for row_idx, row in enumerate(sheet.iter_rows(min_row=header_row + 1, values_only=True),
                                      start=header_row + 1):
            if not row or date_column >= len(row):
                continue
            work_date = _cell_date(row[date_column])
            if work_date is None:
                if all(value is None or str(value).strip() == "" for value in row):
                    continue
                issues.append({"row": row_idx, "reason": "invalid_or_missing_date"})
                continue
            if work_date in seen:
                issues.append({"row": row_idx, "date": work_date.isoformat(), "reason": "duplicate_date"})
                continue
            seen.add(work_date)
            shift = _cell_shift(row[guard_column] if guard_column < len(row) else None)
            if shift is None:
                issues.append({"row": row_idx, "date": work_date.isoformat(), "employee_id": guard_id,
                               "reason": "missing_or_invalid_shift_value"})
                continue
            rows.setdefault(work_date, {})[guard_id] = shift
            row_of[(guard_id, work_date)] = row_idx
            guard_dates.setdefault(guard_id, set()).add(work_date)
    if len(found) != len(set(aliases.values())):
        return None
    # A date a guard is missing used to leave the day out of the records with nothing said: a whole day vanished from
    # the month and the preview still read as complete (15 Dec 2026). Every date the file covers is now accounted for
    # per guard, and a date outside the month it covers is named with that month.
    month = _file_month(guard_dates)
    if month is not None:
        for guard_id, dates in guard_dates.items():
            for work_date in sorted(dates):
                if (work_date.year, work_date.month) != month:
                    issues.append({"row": row_of.get((guard_id, work_date)),
                                   "date": work_date.isoformat(), "month": f"{month[0]:04d}-{month[1]:02d}",
                                   "employee_id": guard_id, "employee_header": found[guard_id],
                                   "code": "date_outside_the_month", "reason": "date_outside_the_month",
                                   "params": {"month": f"{month[0]:04d}-{month[1]:02d}",
                                              "date": work_date.strftime('%d/%m/%Y')}})
    in_month = {work_date for dates in guard_dates.values() for work_date in dates
                if month is None or (work_date.year, work_date.month) == month}
    for work_date in sorted(in_month):
        for guard_id, title in found.items():
            if work_date in guard_dates.get(guard_id, set()):
                continue
            issues.append({"row": _nearest_row(row_of, guard_id, work_date, in_month),
                           "date": work_date.isoformat(), "employee_id": guard_id, "employee_header": title,
                           "code": "missing_date_for_guard", "reason": "missing_date_for_guard",
                           # The guard's name travels as its own value: a header with a colon in it was cut in half when
                           # the sentence was assembled by splitting a string (16 Dec 2026).
                           "params": {"date": work_date.strftime('%d/%m/%Y'), "employee": title}})
    records = [{"work_date": work_date, "roster": roster}
               for work_date, roster in sorted(rows.items()) if len(roster) == len(found)]
    return {
        "sheet_name": next(iter(found.values())),
        "employee_headers": {employee_id: title for employee_id, title in found.items()},
        "records": records,
        "issues": issues,
        "status": "needs_review" if issues else "parsed_for_review",
        "layout": "one_sheet_per_guard",
    }


def parse_security_roster_xlsx(file_bytes, employee_aliases, sheet_name=None):
    """Return normalized daily roster rows; never writes or approves assignments.

    employee_aliases maps known spreadsheet employee names to stable employee IDs.
    The sheet must contain a date/day column and every active security employee
    exactly once. At least two active employees are required.
    """
    if not isinstance(file_bytes, (bytes, bytearray)) or not file_bytes:
        raise ValueError("empty_excel_file")
    aliases = {_norm(name): employee_id for name, employee_id in employee_aliases.items()}
    if len(aliases) != len(employee_aliases):
        raise ValueError("employee_aliases_contain_normalization_collisions")
    if len(set(aliases.values())) < 2:
        raise ValueError("aliases_must_resolve_to_at_least_two_unique_security_employees")

    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, EOFError, OSError, KeyError, ValueError) as exc:
        # Only what a file the operator chose can cause. Anything else is a fault in this code and must surface as one:
        # a bare Exception here told the operator their file was unreadable when the bug was ours (16 Dec 2026).
        raise ValueError("invalid_or_unsupported_excel_workbook") from exc

    try:
        per_guard = _per_guard_sheets(workbook, aliases, sheet_name)
        if per_guard is not None:
            return per_guard
        sheets = [workbook[sheet_name]] if sheet_name else workbook.worksheets
        empty_header_result = None
        for sheet in sheets:
            header = None
            date_col = None
            employee_cols = {}
            employee_headers = {}
            header_row = None
            for row_idx, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                normalized = [_norm(v) for v in row]
                employee_positions = [
                    (idx, alias) for idx, alias in enumerate(normalized) if alias in aliases
                ]
                date_candidates = [
                    idx for idx, value in enumerate(normalized)
                    if value in {"date", "day", "التاريخ", "اليوم", "日期"}
                ]
                if len(date_candidates) > 1:
                    # A day-name header ("Day", "اليوم", "星期") beside the date header is not a second date column:
                    # the date header wins and the day name stays unused.
                    preferred = [idx for idx in date_candidates if normalized[idx] not in _WEEKDAY_HEADERS]
                    if len(preferred) == 1:
                        date_candidates = preferred
                if len(date_candidates) != 1:
                    continue
                date_column = date_candidates[0]
                # Only the day column - the one next to the date column - may carry a weekday name as its header. Anywhere
                # else such a header is an employee column like any other and is reported, never dropped: a guard whose
                # name is "Sunday" keeps his column.
                day_column = {idx for idx in (date_column - 1, date_column + 1) if idx >= 0}
                recognized_columns = {idx for idx, _alias in employee_positions}
                unknown_columns = [
                    idx for idx, value in enumerate(row)
                    if idx != date_column and value is not None and str(value).strip()
                    and idx not in recognized_columns
                    and not (idx in day_column
                             and (normalized[idx] in _WEEKDAY_NAMES or normalized[idx] in _WEEKDAY_HEADERS))
                ]
                if unknown_columns:
                    return {
                        "sheet_name": sheet.title,
                        "employee_headers": {},
                        "records": [],
                        "issues": [
                            {
                                "row": row_idx, "column": idx + 1,
                                "employee_header": str(row[idx]).strip(),
                                "reason": "unknown_security_employee_header",
                            }
                            for idx in unknown_columns
                        ],
                        "status": "needs_review",
                    }

                # Do not collapse repeated employee headers into a dict: doing so
                # silently discards one of the columns and can misassign shifts.
                positions_by_employee = {}
                for idx, alias in employee_positions:
                    positions_by_employee.setdefault(aliases[alias], []).append(idx)
                duplicate_headers = [
                    {"row": row_idx, "column": idx + 1,
                     "employee_header": str(row[idx]).strip(),
                     "reason": "duplicate_employee_header"}
                    for employee_id, indexes in positions_by_employee.items()
                    if len(indexes) > 1
                    for idx in indexes[1:]
                ]
                if duplicate_headers:
                    return {
                        "sheet_name": sheet.title,
                        "employee_headers": {},
                        "records": [],
                        "issues": duplicate_headers,
                        "status": "needs_review",
                    }

                found = {employee_id: indexes[0] for employee_id, indexes in positions_by_employee.items()}
                if len(found) == len(set(aliases.values())):
                    header = row
                    employee_cols = {
                        employee_id: idx for employee_id, idx in found.items()
                    }
                    employee_headers = {
                        employee_id: str(row[idx]).strip() for employee_id, idx in found.items()
                    }
                    date_col = date_candidates[0]
                    header_row = row_idx
                    break
            if header is None:
                continue

            records = []
            issues = []
            seen_dates = set()
            row_rows = {}
            for row_idx, row in enumerate(
                sheet.iter_rows(min_row=header_row + 1, values_only=True),
                start=header_row + 1,
            ):
                if not row or date_col >= len(row):
                    continue
                work_date = _cell_date(row[date_col])
                if work_date is None:
                    if all(v is None or str(v).strip() == "" for v in row):
                        continue
                    issues.append({"row": row_idx, "reason": "invalid_or_missing_date"})
                    continue
                if work_date in seen_dates:
                    issues.append({"row": row_idx, "date": work_date.isoformat(),
                                   "reason": "duplicate_date"})
                    continue
                seen_dates.add(work_date)
                row_rows[work_date] = row_idx
                roster = {}
                for employee_id, col_idx in employee_cols.items():
                    value = row[col_idx] if col_idx < len(row) else None
                    shift = _cell_shift(value)
                    if shift is None:
                        issues.append({"row": row_idx, "date": work_date.isoformat(),
                                       "employee_id": employee_id,
                                       "reason": "missing_or_invalid_shift_value"})
                    else:
                        roster[employee_id] = shift
                if len(roster) == len(employee_cols):
                    records.append({"work_date": work_date, "roster": roster})
            # A day whose row is simply gone leaves no trace at all in a grid: the dates either side of it are there and
            # the month reads as one day shorter. Every day between the first and last date the sheet carries is named.
            for missing_date, missing_row in _missing_days_in_the_grid(seen_dates, row_rows):
                issues.append({"row": missing_row, "date": missing_date.isoformat(),
                               "code": "missing_date_in_the_month", "reason": "missing_date_in_the_month",
                               "params": {"date": missing_date.strftime('%d/%m/%Y')}})
            if not records and not issues:
                empty_header_result = {
                    "sheet_name": sheet.title,
                    "employee_headers": employee_headers,
                    "records": [],
                    "issues": [{
                        "row": header_row,
                        "reason": "no_valid_roster_rows",
                    }],
                    "status": "needs_review",
                }
                # A header-only worksheet is not necessarily the roster sheet.
                # When auto-detecting, keep looking for a later worksheet with
                # actual rows; an explicitly selected worksheet remains final.
                if sheet_name:
                    return empty_header_result
                continue
            return {
                "sheet_name": sheet.title,
                "employee_headers": employee_headers,
                "records": records,
                "issues": issues,
                "status": "needs_review" if issues else "parsed_for_review",
            }
        if empty_header_result is not None:
            return empty_header_result
        raise ValueError("security_roster_header_not_found")
    finally:
        workbook.close()
