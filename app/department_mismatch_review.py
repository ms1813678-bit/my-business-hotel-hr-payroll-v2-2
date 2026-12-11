"""Department-comparison mismatch days listed for attendance review (G2).

Returned department days that cannot be registered factually (blank/unknown
code, presence without a readable punch, leave with a same-day punch) become
needs_review AttendanceDailyRecord rows carrying the comparison evidence.
Facts only: no times, no approval and no register entry are inferred. An
existing record for the same employee/day is referenced, never modified.
"""
import json
import re
from datetime import date

from sqlalchemy import select

from app.leave_transition_draft import canonical
from app.models import AttendanceDailyRecord, AuditLog, LeaveHoliday

MISMATCH_NOTE_SOURCE = 'department_comparison_mismatch'
MISMATCH_KINDS = ('unknown_department_day', 'presence_without_punch', 'leave_with_punch',
    # 0012 auto-handling reasons: each lists the day for HR, nothing is decided for them.
    'leave_with_fingerprint_absence', 'presence_not_clean', 'short_presence_day', 'balance_not_enough',
    'holiday_not_listed', 'register_differs', 'outside_service',
    'register_blocked')


def mismatch_notes(*, comparison_id, kind, code, sheet, cell, punches):
    if (not isinstance(comparison_id, str) or re.fullmatch('[0-9a-f]{64}', comparison_id) is None
            or kind not in MISMATCH_KINDS
            or (code is not None and code not in {'P', 'A', 'H', 'W', 'S', 'U'})
            or not isinstance(sheet, str) or len(sheet) > 200
            or not isinstance(cell, str) or len(cell) > 20
            or type(punches) is not list or len(punches) > 64
            or any(not isinstance(p, str) or len(p) > 40 for p in punches)):
        raise ValueError('Bounded mismatch evidence required.')
    return canonical(dict(source=MISMATCH_NOTE_SOURCE, comparison_id=comparison_id, kind=kind,
        code=code, sheet=sheet, cell=cell, punches=punches))


def _notes_source(notes):
    if not isinstance(notes, str) or len(notes) > 20000:
        return None
    try:
        value = json.loads(notes)
    except ValueError:
        return None
    return value.get('source') if type(value) is dict else None


def create_mismatch_review_record(db, *, employee_id, work_date, comparison_id, kind, code,
        sheet, cell, punches, actor, reason):
    """List one mismatch day; reference an existing row without touching it."""
    if type(employee_id) is not int or not 1 <= employee_id <= 2147483647 or type(work_date) is not date:
        raise ValueError('Exact employee and work date required.')
    notes = mismatch_notes(comparison_id=comparison_id, kind=kind, code=code,
        sheet=sheet, cell=cell, punches=punches)
    existing = db.scalar(select(AttendanceDailyRecord).where(
        AttendanceDailyRecord.employee_id == employee_id,
        AttendanceDailyRecord.work_date == work_date).execution_options(populate_existing=True))
    if existing is not None:
        # The row already carries its own evidence (a punch or a fingerprint absence, for example),
        # so it is referenced, never rewritten. The listing is recorded as its own audit row: that
        # is what the HR list and the resolve action read for such a day.
        if existing.status not in ('approved', 'rejected'):
            db.add(AuditLog(actor=actor, action='department_mismatch_review_listed',
                entity_type='attendance_daily_record', entity_id=str(existing.id),
                new_value=notes, reason=reason))
            db.flush()
        return existing, False
    record = AttendanceDailyRecord(employee_id=employee_id, work_date=work_date,
        status='needs_review', review_notes=notes)
    db.add(record)
    db.flush()
    db.add(AuditLog(actor=actor, action='department_mismatch_review_listed',
        entity_type='attendance_daily_record', entity_id=str(record.id),
        new_value=notes, reason=reason))
    # Leave the session clean for callers that re-derive right after listing.
    db.flush()
    return record, True


LISTED_AUDIT_ACTION = 'department_mismatch_review_listed'


def listed_for_review(db, record_id):
    """True when this record was listed for department-file review, including a pre-existing row."""
    return db.scalar(select(AuditLog.id).where(
        AuditLog.action == LISTED_AUDIT_ACTION,
        AuditLog.entity_type == 'attendance_daily_record',
        AuditLog.entity_id == str(record_id)).limit(1)) is not None


# A rest day is a day the schedule calls OFF or W, the department file writes W, or a date HR recorded as an official
# holiday. The three rest-day decisions belong to those days only: a leave day (A, S, H, a leave name) is not a rest
# day, and offering the decisions there would let a leave day close with no leave spent and no work recorded
# (11 Dec 2026).
REST_DAY_VALUES = frozenset({'OFF', 'W'})
# The department file's leave codes. A day one of them names is a leave, not a rest day, whatever the schedule says:
# the department file is the source that decides the leave type (Mo, 4 Dec 2026 19:26). W is not one of them - the
# department file's W is the weekly rest itself, the same day the schedule calls a rest day.
LEAVE_CODES = frozenset({'A', 'S', 'H'})


SCHEDULE_CELL_TOKEN = "schedule_cell="


def notes_payload(raw):
    """A day's stored notes as a dict.

    Two shapes are stored: the JSON payload the mismatch review writes, and the plain sentence the reconciliation
    writes (`attendance_workflow.persist_daily_attendance_proposal`) - issues joined with "; " plus, since 11 Dec 2026,
    one `schedule_cell=` token. The reader understands both, because a reader that understood only JSON saw every
    reconciliation row as an empty payload and answered "unknown" for all of them (11 Dec 2026). A note in neither
    shape stays unknown: it never becomes a work day and never becomes a rest day.
    """
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        value = None
    if type(value) is dict:
        return value
    payload = {}
    issues = []
    for part in text.split("; "):
        part = part.strip()
        if not part:
            continue
        if part.startswith(SCHEDULE_CELL_TOKEN):
            payload["schedule"] = part[len(SCHEDULE_CELL_TOKEN):].strip()
        else:
            issues.append(part)
    if issues:
        payload["issues"] = issues
    if "schedule" not in payload:
        # Written before the schedule token existed: the row says nothing about what the schedule called the day, so it
        # stays unknown - never a work day, never a rest day - and the screen asks for the missing source.
        payload["legacy_text"] = True
    return payload


REST, LEAVE, UNKNOWN, WORK = 'rest', 'leave', 'unknown', 'work'


def department_code_of(payload):
    """The department file's own code for the day, read from the stored notes.

    The cell first, then the department value inside an issue's difference. One reader, because `rest_day_state` and the
    rest-day writer must see the same code: the state collapses P into "rest" whenever the schedule cell says OFF, and
    a P with no punch is an absence, not a rest day (11 Dec 2026).
    """
    payload = payload or {}
    code = str(payload.get('code') or '').strip().upper()
    if code:
        return code
    for issue in payload.get('issues') or []:
        if not isinstance(issue, dict):
            continue
        code = str((issue.get('difference') or {}).get('department') or '').strip().upper()
        if code:
            return code
    return ''


def rest_day_state(*, payload, official_holiday=False):
    """What this day is: a rest day, a leave day, a work day, or a day the notes cannot describe.

    'unknown' is the case the guard used to answer "rest" for: notes this app did not write. Answering "rest" there let
    a row with no readable source accept a rest-day decision, and REST_IGNORE then closed a day with no leave spent and
    no work recorded. Saying "unknown" keeps the row open and lets the screen ask for the missing source
    (11 Dec 2026).
    """
    payload = payload or {}
    if not payload:
        # A recorded official holiday is a rest day by its date, so it needs no notes to say so. Any other day whose
        # notes cannot be read is unknown, not rest.
        return REST if official_holiday else UNKNOWN
    department_code = department_code_of(payload)
    schedule_rest = str(payload.get("schedule") or "").strip().upper() in REST_DAY_VALUES
    for issue in payload.get('issues') or []:
        if not isinstance(issue, dict):
            continue
        if issue.get('code') == 'official_holiday_but_punched':
            official_holiday = True
        difference = issue.get('difference') or {}
        if str(difference.get('schedule') or '').strip().upper() in REST_DAY_VALUES:
            schedule_rest = True
    if department_code in LEAVE_CODES or str(payload.get("schedule") or "").strip().upper() in LEAVE_CODES:
        # A cell the schedule filled with a leave name is a leave day, whether the punch is there or not.
        return LEAVE
    if official_holiday or schedule_rest or department_code == 'W':
        return REST
    if payload.get("legacy_text"):
        # The plain note says which issue the row carries, not what the day was. Answering WORK there let a row with no
        # readable source accept a work decision, and answering REST closed it as a rest day with nothing behind it.
        return UNKNOWN
    return WORK


def rest_day_decisions_apply(*, payload, official_holiday=False):
    """Whether the three rest-day decisions belong to this day."""
    return rest_day_state(payload=payload, official_holiday=official_holiday) == REST


def listed_review_days(db, *, comparison_sha, limit=200):
    """Open days listed for this comparison, whether the row was created or already existed.

    Returns dicts of record id, employee, date, kind, code, detail and balance. A row that already
    existed keeps its own notes, so its kind and code come from the listing audit instead.
    """
    found = {}
    rows = db.scalars(select(AttendanceDailyRecord).where(
        AttendanceDailyRecord.status.not_in(('approved', 'rejected')),
        AttendanceDailyRecord.review_notes.like('%' + comparison_sha + '%')).order_by(
        AttendanceDailyRecord.work_date, AttendanceDailyRecord.employee_id).limit(limit)).all()
    for record in rows:
        found[record.id] = (record, None)
    audits = db.scalars(select(AuditLog).where(
        AuditLog.action == LISTED_AUDIT_ACTION,
        AuditLog.new_value.like('%' + comparison_sha + '%')).order_by(AuditLog.id.desc()).limit(limit)).all()
    for audit in audits:
        try:
            record_id = int(audit.entity_id)
        except (TypeError, ValueError):
            continue
        if record_id in found:
            continue
        record = db.get(AttendanceDailyRecord, record_id, populate_existing=True)
        if record is not None and record.status not in ('approved', 'rejected'):
            found[record_id] = (record, audit.new_value)
    dates = {record.work_date for record, _ in found.values()}
    holidays = set(db.scalars(select(LeaveHoliday.holiday_date).where(
        LeaveHoliday.holiday_date.in_(dates))).all()) if dates else set()
    days = []
    for record, audit_notes in found.values():
        notes = None
        for raw in (record.review_notes, audit_notes):
            try:
                value = json.loads(raw or '')
            except (TypeError, ValueError):
                continue
            if type(value) is dict and value.get('source') == MISMATCH_NOTE_SOURCE:
                notes = value
                break
        days.append(dict(id=record.id, employee_id=record.employee_id, date=record.work_date,
                         kind=(notes or {}).get('kind'), code=(notes or {}).get('code'),
                         detail=(notes or {}).get('detail', ''), balance=(notes or {}).get('balance'),
                         rest_day=rest_day_decisions_apply(payload=notes,
                                                           official_holiday=record.work_date in holidays),
                         rest_day_unknown=rest_day_state(payload=notes,
                                                         official_holiday=record.work_date in holidays) == UNKNOWN))
    days.sort(key=lambda item: (item['date'], item['employee_id']))
    return days[:limit]


def pending_mismatch_review_exists(db, *, period_start, period_end):
    """True when an unresolved department-mismatch row sits inside the period."""
    rows = db.scalars(select(AttendanceDailyRecord.review_notes).where(
        AttendanceDailyRecord.work_date >= period_start,
        AttendanceDailyRecord.work_date <= period_end,
        AttendanceDailyRecord.status.not_in(('approved', 'rejected')),
        AttendanceDailyRecord.review_notes.is_not(None),
        AttendanceDailyRecord.review_notes.like('%' + MISMATCH_NOTE_SOURCE + '%'))).all()
    return any(_notes_source(notes) == MISMATCH_NOTE_SOURCE for notes in rows)
