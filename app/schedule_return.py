"""Weekly shift-schedule return (U3): verify the returned week workbook, validate every cell, store the week.

Mo, 4 Dec 2026 18:10 : the shift schedule with leaves is the second of the three attendance sources.
The system never creates shifts; it links, verifies and reviews. A week is exported empty (U2), the department manager
fills each day with a shift start time, one leave name, or OFF, and returns the same file. This module is the return
half: it refuses a file that is not this week's own file, reports every bad cell without writing anything, and writes
schedule_cells only when the whole week is clean.

The tables are U1's (app/models.py ScheduleWeek and ScheduleCell, migration 0122_schedule_weeks). A cell left empty is
not recorded: it is not OFF and not a shift, so the day has no schedule entry and the comparator reports the missing
source instead of this module inventing a value.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile

from openpyxl import load_workbook
from sqlalchemy import delete, select

from app.department_workbook import _inspect_container
from app.digits import western_digits
from app.models import AuditLog, Employee, LeaveType, ScheduleCell, ScheduleExportIssue, ScheduleWeek
from app.threeway_types import DayFacts

MAX_PAYLOAD_BYTES = 10_000_000
WEEK_DAYS = 7
STATUS_DRAFT, STATUS_RETURNED, STATUS_APPROVED = "draft", "returned", "approved"
KIND_SHIFT, KIND_OFF, KIND_LEAVE = "shift", "off", "leave"
OFF_TOKEN = "OFF"
DEFAULT_FIRST_EMPLOYEE_ROW = 7
DEFAULT_FIRST_DATE_COLUMN = 3
_TIME_TEXT = re.compile(r"([0-9]{1,2}):([0-9]{2})")
_EXPORT_ID_TEXT = re.compile(r"[0-9]{1,9}")


class ScheduleReturnRefused(ValueError):
    """The file is not a clean return of this week's own file. Nothing was written; the code says why."""


@dataclass(frozen=True)
class WeekManifest:
    """The hidden manifest U2 writes into the export: the reference the return is matched by, never workbook authority."""
    export_id: int
    department_id: int
    week_start: date
    employee_ids: tuple[int, ...]
    first_employee_row: int | None = DEFAULT_FIRST_EMPLOYEE_ROW
    first_date_column: int = DEFAULT_FIRST_DATE_COLUMN
    immutable_digest: str | None = None


@dataclass(frozen=True)
class ReturnedCell:
    employee_id: int
    work_date: date
    kind: str
    shift_start: time | None
    leave_name: str | None
    sheet: str
    cell: str
    raw: str | None


@dataclass(frozen=True)
class ReturnIssue:
    code: str
    employee_id: int | None
    work_date: date | None
    sheet: str
    cell: str
    raw: str | None


@dataclass(frozen=True)
class ParsedWeek:
    week_id: int
    export_id: int
    department_id: int
    week_start: date
    week_end: date
    cells: tuple[ReturnedCell, ...]
    issues: tuple[ReturnIssue, ...]


# --- manifest ---------------------------------------------------------------------------------------------------

def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ScheduleReturnRefused("manifest_duplicate_key")
        result[key] = value
    return result


def _export_id(raw):
    """The week's export reference. U1 stores it as an integer id; a numeric text value in the file means the same id."""
    if type(raw) is int and 1 <= raw <= 999_999_999:
        return raw
    if isinstance(raw, str) and _EXPORT_ID_TEXT.fullmatch(western_digits(raw).strip()):
        return int(western_digits(raw).strip())
    raise ScheduleReturnRefused("manifest_export_id")


def decode_week_manifest(text: str) -> WeekManifest:
    if not isinstance(text, str) or len(text.encode()) > 200_000:
        raise ScheduleReturnRefused("manifest_missing")
    try:
        raw = json.loads(text, object_pairs_hook=_pairs,
                         parse_constant=lambda _: (_ for _ in ()).throw(ScheduleReturnRefused("manifest_invalid")))
    except (RecursionError, TypeError) as exc:
        raise ScheduleReturnRefused("manifest_invalid") from exc
    if type(raw) is not dict:
        raise ScheduleReturnRefused("manifest_invalid")
    if "employee_ids" not in raw and isinstance(raw.get("manifest"), dict):
        # the department workbook codec wraps its fields under "manifest"; accept the same shape here
        raw = {"version": raw.get("version"), **raw["manifest"]}
    if type(raw.get("version")) is not int or raw["version"] != 1:
        raise ScheduleReturnRefused("manifest_version")
    export_id = _export_id(next((raw[key] for key in ("export_id", "export_reference", "exportId")
                                 if key in raw), None))
    department_id = raw.get("department_id")
    if type(department_id) is not int or department_id < 1:
        raise ScheduleReturnRefused("manifest_department")
    week_start = raw.get("week_start")
    if not isinstance(week_start, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", week_start):
        raise ScheduleReturnRefused("manifest_week_start")
    try:
        start = date.fromisoformat(week_start)
    except ValueError as exc:
        raise ScheduleReturnRefused("manifest_week_start") from exc
    if start.weekday() != 5:
        raise ScheduleReturnRefused("manifest_week_start")
    employee_ids = raw.get("employee_ids")
    if (type(employee_ids) is not list or not 1 <= len(employee_ids) <= 500
            or any(type(value) is not int or value < 1 for value in employee_ids)
            or len(set(employee_ids)) != len(employee_ids)):
        raise ScheduleReturnRefused("manifest_employees")
    first_date_column = raw.get("first_date_column", DEFAULT_FIRST_DATE_COLUMN)
    if type(first_date_column) is not int or not 3 <= first_date_column <= 10_000:
        raise ScheduleReturnRefused("manifest_layout")
    first_employee_row = raw.get("first_employee_row", DEFAULT_FIRST_EMPLOYEE_ROW)
    if first_employee_row is not None and (type(first_employee_row) is not int
                                          or not 3 <= first_employee_row <= 10_000):
        raise ScheduleReturnRefused("manifest_layout")
    digest = raw.get("immutable_digest")
    if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise ScheduleReturnRefused("manifest_invalid")
    if digest is not None and first_employee_row is None:
        raise ScheduleReturnRefused("manifest_layout")
    return WeekManifest(export_id, department_id, start, tuple(employee_ids),
                        first_employee_row, first_date_column, digest)


def _manifest_sheet(workbook):
    hidden = [ws for ws in workbook.worksheets if ws.sheet_state != "visible"]
    if len(hidden) != 1:
        raise ScheduleReturnRefused("manifest_sheet_missing")
    return hidden[0]


def _manifest_text(workbook, sheet):
    for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 50), max_col=8):
        for cell in row:
            value = cell.value
            if isinstance(value, str) and value.lstrip().startswith("{"):
                return value
    raise ScheduleReturnRefused("manifest_missing")


def _week_sheet(workbook):
    visible = [ws for ws in workbook.worksheets if ws.sheet_state == "visible"]
    if len(visible) != 1:
        raise ScheduleReturnRefused("week_sheet_missing")
    return visible[0]


# --- cells -------------------------------------------------------------------------------------------------------

def _parse_time(raw):
    """A shift start time as HH:MM, accepting Arabic-Indic digits. None when the text is not a time."""
    text = western_digits(raw).strip()
    matched = _TIME_TEXT.fullmatch(text)
    if matched is None:
        return None
    hour, minute = int(matched.group(1)), int(matched.group(2))
    if hour > 23 or minute > 59:
        return None
    return time(hour, minute)


def _cell_time(value):
    if isinstance(value, time):
        return value.replace(microsecond=0)
    if isinstance(value, datetime):
        return value.time().replace(microsecond=0)
    if isinstance(value, float) and 0 <= value < 1:
        # SCH-2 (9 Dec 2026): an Excel time fraction just under 1 (0.9999 = 23:59:51) rounds to 1440 minutes, and
        # time(24, 0) raised a raw English ValueError that reached the user as the issue's code. The comparison works to
        # the minute, so the value clips to the last minute of the day instead of failing.
        minutes = min(round(value * 24 * 60), 23 * 60 + 59)
        return time(minutes // 60, minutes % 60)
    return None


def leave_names(db):
    """Known leave names: the existing leave types, by Arabic name, English name and code. Never invented here."""
    names = {}
    for code, name_ar, name_en in db.execute(select(LeaveType.code, LeaveType.name_ar, LeaveType.name_en)).all():
        for value in (code, name_ar, name_en):
            if isinstance(value, str) and value.strip():
                names.setdefault(value.strip().casefold(), code)
    return names


def _cell_facts(value, known_leaves):
    """Returns (kind, shift_start, leave_name), None for an empty cell, or raises ValueError with the issue code."""
    if value is None:
        return None
    if isinstance(value, str):
        text = western_digits(value).strip()
        if not text:
            return None
        if text.casefold() == OFF_TOKEN.casefold():
            return (KIND_OFF, None, None)
        parsed = _parse_time(text)
        if parsed is not None:
            return (KIND_SHIFT, parsed, None)
        code = known_leaves.get(text.casefold())
        if code is not None:
            return (KIND_LEAVE, None, code)
        raise ValueError("invalid_time" if (":" in text or text.isdigit()) else "unknown_leave")
    parsed = _cell_time(value)
    if parsed is not None:
        return (KIND_SHIFT, parsed, None)
    raise ValueError("invalid_cell_value")


# --- parse -------------------------------------------------------------------------------------------------------

def _first_employee_row(sheet, code_column: int, first_code):
    """The row the employee grid starts on, when the manifest does not name it: the first row carrying the first code."""
    if first_code is None:
        return None
    for row_number in range(2, min(sheet.max_row, 60) + 1):
        if str(sheet.cell(row_number, code_column).value or "").strip() == str(first_code):
            return row_number
    return None


def _resolve_week(db, manifest: WeekManifest):
    """The week row this workbook claims, refused when the number does not name exactly one week (SCH-1, 9 Dec 2026).

    The row used to be taken with an unordered `.first()`, so when two weeks shared one export number the database
    decided which week the file belonged to: a valid returned file was refused as another week's, and the same file
    resolved differently between runs. The number now comes from a locked counter and schedule_weeks.export_id is
    unique (migration 0135), so a number that still names two rows means the register is inconsistent. Refusing it as
    `foreign_workbook` says what the screen already says for a file that is not this week's own, and needs no new
    wording; guessing between the two rows would store cells against the wrong week.
    """
    week_ids = set(db.execute(select(ScheduleExportIssue.week_id)
                              .where(ScheduleExportIssue.export_id == manifest.export_id)).scalars().all())
    if not week_ids:
        # A register row written before migration 0136 has no issue row; its current number is still valid.
        week_ids = set(db.execute(select(ScheduleWeek.id)
                                  .where(ScheduleWeek.export_id == manifest.export_id)).scalars().all())
    if len(week_ids) != 1:
        raise ScheduleReturnRefused("foreign_workbook")
    rows = db.execute(
        select(ScheduleWeek.id, ScheduleWeek.department_id, ScheduleWeek.week_start, ScheduleWeek.status)
        .where(ScheduleWeek.id == next(iter(week_ids)))
    ).mappings().all()
    if not rows:
        raise ScheduleReturnRefused("foreign_workbook")
    row = rows[0]
    if row["department_id"] != manifest.department_id:
        raise ScheduleReturnRefused("wrong_department")
    if row["week_start"] != manifest.week_start:
        raise ScheduleReturnRefused("wrong_week")
    return row


def parse_returned_week(db, payload: bytes) -> ParsedWeek:
    """Verify one returned week workbook against the week it claims, and validate every cell.

    Refuses (ScheduleReturnRefused, nothing written) a file that is not this week's own file: unknown export
    reference, another department, another week, an unsafe container, a broken manifest, or an employee grid that
    does not match the export. A clean file whose cells are not all valid comes back with those
    issues and no cells to store.
    """
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        raise ScheduleReturnRefused("empty_file")
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ScheduleReturnRefused("file_too_large")
    payload = bytes(payload)
    try:
        _inspect_container(payload)
    except ScheduleReturnRefused:
        raise
    except ValueError as exc:
        raise ScheduleReturnRefused("unsafe_workbook") from exc
    except (BadZipFile, OSError) as exc:
        # A PDF, a photo or an empty "PK" is not a workbook at all: HR gets the unreadable-file sentence, not a
        # server error page (9 Dec 2026).
        raise ScheduleReturnRefused("unreadable_workbook") from exc
    try:
        workbook = load_workbook(BytesIO(payload), data_only=False, keep_links=False)
    except Exception as exc:
        raise ScheduleReturnRefused("unreadable_workbook") from exc
    try:
        manifest = decode_week_manifest(_manifest_text(workbook, _manifest_sheet(workbook)))
        week = _resolve_week(db, manifest)
        sheet = _week_sheet(workbook)
        if manifest.immutable_digest is not None and immutable_digest(workbook, manifest) != manifest.immutable_digest:
            raise ScheduleReturnRefused("tampered_workbook")
        codes = {row[0]: row[1] for row in db.execute(
            select(Employee.id, Employee.code).where(Employee.department_id == week["department_id"])).all()}
        first_row, first_column = manifest.first_employee_row, manifest.first_date_column
        if sheet.max_column < first_column + WEEK_DAYS - 1:
            raise ScheduleReturnRefused("week_grid_missing")
        if first_row is None:
            first_row = _first_employee_row(sheet, first_column - 2, codes.get(manifest.employee_ids[0]))
            if first_row is None:
                raise ScheduleReturnRefused("week_grid_missing")
        issues, cells = [], []
        known_leaves = leave_names(db)
        for index, employee_id in enumerate(manifest.employee_ids):
            row_number = first_row + index
            expected_code = codes.get(employee_id)
            if expected_code is None:
                raise ScheduleReturnRefused("manifest_employees")
            if str(sheet.cell(row_number, first_column - 2).value or "").strip() != str(expected_code):
                raise ScheduleReturnRefused("tampered_workbook")
            for offset in range(WEEK_DAYS):
                work_date = manifest.week_start + timedelta(days=offset)
                cell = sheet.cell(row_number, first_column + offset)
                raw = cell.value
                if cell.data_type == "f":
                    issues.append(ReturnIssue("formula_is_not_day_evidence", employee_id, work_date,
                                              sheet.title, cell.coordinate, str(raw)))
                    continue
                try:
                    facts = _cell_facts(raw, known_leaves)
                except ValueError as exc:
                    issues.append(ReturnIssue(str(exc), employee_id, work_date, sheet.title, cell.coordinate,
                                              None if raw is None else str(raw)))
                    continue
                if facts is None:
                    continue
                kind, shift_start, leave_name = facts
                cells.append(ReturnedCell(employee_id, work_date, kind, shift_start, leave_name,
                                          sheet.title, cell.coordinate, str(raw)))
        week_end = manifest.week_start + timedelta(days=WEEK_DAYS - 1)
        if issues:
            return ParsedWeek(week["id"], manifest.export_id, week["department_id"], manifest.week_start,
                              week_end, (), tuple(issues))
        return ParsedWeek(week["id"], manifest.export_id, week["department_id"], manifest.week_start,
                          week_end, tuple(cells), ())
    finally:
        workbook.close()


def immutable_digest(workbook, manifest: WeekManifest) -> str:
    """Digest of everything the manager must not change: every cell of the week sheet outside the entry grid.

    The hidden manifest sheet is excluded: it is the reference itself, and it is matched against the week row instead.
    U2 writes this digest when it builds the export; a return whose protected cells no longer match is refused.
    """
    if manifest.first_employee_row is None:
        raise ValueError("immutable_digest needs the manifest layout (first_employee_row)")
    entry_rows = range(manifest.first_employee_row,
                       manifest.first_employee_row + len(manifest.employee_ids))
    entry_columns = range(manifest.first_date_column, manifest.first_date_column + WEEK_DAYS)
    rows = []
    for sheet in workbook.worksheets:
        if sheet.sheet_state != "visible":
            continue
        for row in sheet.iter_rows():
            for cell in row:
                if cell.row in entry_rows and cell.column in entry_columns:
                    continue
                if cell.value is None:
                    continue
                rows.append((sheet.title, cell.coordinate, cell.data_type, str(cell.value)))
    return sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


# --- store -------------------------------------------------------------------------------------------------------

def _number_names_week(db, week_id: int, export_id: int) -> bool:
    """Whether this number was issued for this week (SCH-3 a): an earlier file survives a re-export."""
    issued = db.scalar(select(ScheduleExportIssue.id)
                       .where(ScheduleExportIssue.week_id == week_id, ScheduleExportIssue.export_id == export_id))
    if issued is not None:
        return True
    current = db.scalar(select(ScheduleWeek.export_id).where(ScheduleWeek.id == week_id))
    return current == export_id


def store_returned_week(db, parsed: ParsedWeek, actor):
    """Write a clean parsed week and set the week to returned. Replaces an earlier return of the same week."""
    if parsed.issues:
        raise ScheduleReturnRefused("issues_must_be_cleared")
    week = db.scalars(select(ScheduleWeek).where(ScheduleWeek.id == parsed.week_id).with_for_update()).one_or_none()
    if week is None or not _number_names_week(db, parsed.week_id, parsed.export_id):
        raise ScheduleReturnRefused("foreign_workbook")
    previous = week.status
    db.execute(delete(ScheduleCell).where(ScheduleCell.week_id == parsed.week_id))
    db.add_all([ScheduleCell(week_id=parsed.week_id, employee_id=cell.employee_id, work_date=cell.work_date,
                             kind=cell.kind, shift_start=cell.shift_start, leave_name=cell.leave_name)
                for cell in parsed.cells])
    week.status = STATUS_RETURNED
    db.add(AuditLog(actor=getattr(actor, "username", str(actor)), action="schedule_week_returned",
                    entity_type="schedule_week", entity_id=str(parsed.week_id),
                    old_value=previous, new_value=STATUS_RETURNED))
    # The caller owns the transaction: the route commits once after this returns, so a refusal later in the route
    # can still roll the whole return back (no half-written week).
    db.flush()
    return parsed.week_id


# --- facts -------------------------------------------------------------------------------------------------------

def week_cells(db, period_start: date, period_end: date):
    """The stored schedule cells that speak for the period: returned or approved weeks, never a draft.

    Approval is a later state of the same answer, so leaving it out dropped every approved week out of the schedule
    evidence while the month view kept showing it (review, 10 Dec 2026).
    """
    statement = (
        select(ScheduleCell.employee_id, ScheduleCell.work_date, ScheduleCell.kind,
               ScheduleCell.shift_start, ScheduleCell.leave_name, ScheduleWeek.id)
        .join(ScheduleWeek, ScheduleCell.week_id == ScheduleWeek.id)
        .where(ScheduleWeek.status.in_((STATUS_RETURNED, STATUS_APPROVED)))
        .where(ScheduleCell.work_date >= period_start, ScheduleCell.work_date <= period_end)
        .order_by(ScheduleCell.employee_id, ScheduleCell.work_date)
    )
    return db.execute(statement).all()


def draft_weeks_in_period(db, period_start: date, period_end: date) -> list[tuple[int, date]]:
    """Schedule weeks covering the period that the department has not returned yet.

    Mo's decision (`knowledge/decisions/my-business-hotel-shift-schedules-and-three-source-review.md`): the weekly flow
    has no separate approval step - returning the schedule is enough, and approval is at month level; the unused
    "approved" state was sent to the trash branch on 5 Dec 2026. So a returned week is finished as far as the month is
    concerned, and only a draft week is a schedule that has not come back at all. The month approval asks this first and
    refuses by name, because a month approved on a draft schedule has no evidence behind its days.
    """
    statement = (
        select(ScheduleWeek.id, ScheduleWeek.week_start)
        .where(ScheduleWeek.status == STATUS_DRAFT)
        .where(ScheduleWeek.week_start <= period_end)
        .where(ScheduleWeek.week_start >= period_start - timedelta(days=6))
        .order_by(ScheduleWeek.week_start, ScheduleWeek.id)
    )
    return [(row[0], row[1]) for row in db.execute(statement).all()]


def facts_from_cell(row) -> DayFacts:
    employee_id, work_date, kind, shift_start, leave_name, week_id = row
    return DayFacts(source="schedule", employee_id=employee_id, work_date=work_date,
                    shift_start=shift_start, shift_end=None, is_off=(kind == KIND_OFF),
                    leave_code=(leave_name if kind == KIND_LEAVE else None), evidence_ref=str(week_id))
