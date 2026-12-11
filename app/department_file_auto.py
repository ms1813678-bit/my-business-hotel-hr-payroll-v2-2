"""Department file auto-handling (0012).

Decisions (Mo, relayed 2 Dec 2026): every code is handled by its classification; P is approved from the file
when it matches a clean fingerprint day; a leave code against a same-day punch, and A or S against a fingerprint absence, goes to HR (U with a
fingerprint absence registers: the absence is what U means); not enough balance means no auto-approve (HR confirm with the negative-balance warning); a P day with 5 hours or less worked,
H not in the holidays table (Mo: any W from the Excel is accepted, no weekly-rest check), U against a same-day punch, and a register that
differs from the file go to HR; a re-import never edits what exists; a closed or approved month is refused and
listed; the audit reason reads "معتمد من ملف القسم".

Mechanism (agreed with the parent): A, S, U, H and W become LEAVE REGISTER entries (source "department file").
No leave record is created, and no ledger post happens here. The month earning job is the single owner of the
annual debit: it spends registered A days once at month release and refuses any employee with a leave record
of the annual, weekly-rest or holiday types. P approves the attendance day with the first and last fingerprint
punches. Permissions stay with the caller: this module takes an actor name and never widens who may act.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
import json

from sqlalchemy import select

from app.attendance_excel_only import flagged_ids
from app.attendance_workflow import approve_attendance_day
from app.department_mismatch_review import (create_mismatch_review_record, notes_payload,
                                            rest_day_decisions_apply)
from app.department_workbook_store import decode_receipt_evidence
from app.leave_ledger_read import ledger_balance
from app.leave_register_review import RegisterEdit, prepare_register_edit
from app.time_semantics import local_elapsed_minutes_detail
from app.models import (
    AttendanceDailyRecord, AttendanceMonth, AuditLog, Employee, EmployeeServicePeriod, LeaveHoliday,
    LeaveMonthClose, LeaveMonthEarning, LeaveRegisterEntry, LeaveType, PayrollRun,
)

REGISTER_SOURCE = 'department file'
AUDIT_REASON = 'معتمد من ملف القسم'
IMPORT_AUDIT_ACTION = 'department_file_imported'
AUTO_AUDIT_ACTION = 'department_file_auto_handled'
SHORT_DAY_MAX_WORKED_MINUTES = 300  # Mo 18:39: a P day with 5 hours or less worked goes to HR; above 5 hours auto-approves
LEAVE_CODES = ('A', 'S', 'U', 'H', 'W')
# HR's own statement that the employee attended a day the file marks present but the fingerprint does not cover.
# It writes an explicit present register entry (code ''), never an absence: without it the only decisions open to HR
# on such a day were a manual attendance entry on another screen or an absence that deducts a day (9 Dec 2026).
PRESENT_CODE = 'PRESENT'
# The three decisions on a day the employee punched while the schedule called it rest. They record HR's choice and
# compute nothing: the substitute for work on a rest day is a number for Mo, not for us (11 Dec 2026).
REST_DAY_DECISIONS = {'REST_COMP': 'compensation', 'REST_SUBSTITUTE': 'substitute rest', 'REST_IGNORE': 'ignore'}


@dataclass
class DayOutcome:
    employee_id: int
    work_date: date
    code: str | None
    result: str  # auto | unchanged | review | refused
    reason: str = ''


@dataclass
class AutoResult:
    preparation_id: int
    outcomes: list = field(default_factory=list)

    def count(self, result):
        return sum(1 for o in self.outcomes if o.result == result)


def annual_balance_basis(db, employee_id):
    """One definition for the check and for the HR warning line.

    available = annual ledger balance, minus A days already in the register whose month has no earning receipt
    (they will be spent at month release; this includes A days placed earlier in the same import).
    """
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    # The raw ledger, read as it stands. The automatic pass marks the grants that are due and records nothing
    # (app.leave_carry_expiry_auto, 9 Dec 2026), so an expired grant is still in the ledger here until a manager
    # records its exclusion. Running the pass on this path as well changed the import decisions of six existing cases,
    # so this path keeps its own read until that change is reviewed on its own.
    ledger = Fraction(ledger_balance(db, employee_id, annual.id)) if annual else Fraction(0)
    posted_months = {r for r in db.scalars(select(LeaveMonthEarning.month_start).where(
        LeaveMonthEarning.employee_id == employee_id)).all()}
    pending = sum(1 for d in db.scalars(select(LeaveRegisterEntry.work_date).where(
        LeaveRegisterEntry.employee_id == employee_id, LeaveRegisterEntry.code == 'A')).all()
        if d.replace(day=1) not in posted_months)
    return dict(ledger=ledger, pending=pending, after=ledger - pending - 1)


def balance_line(basis):
    """Audit text only. The HR screen builds the Arabic line from balance_numbers (Mo, 2 Dec 19:08: wording b)."""
    return ('Annual balance %s day(s); registered and not yet posted %s; with this day %s'
            % (_fmt(basis['ledger']), basis['pending'], _fmt(basis['after'])))


def balance_numbers(basis):
    return dict(ledger=_fmt(basis['ledger']), pending=str(basis['pending']), after=_fmt(basis['after']))


def _fmt(value):
    value = Fraction(value)
    return str(value.numerator) if value.denominator == 1 else format(Decimal(value.numerator) / Decimal(value.denominator), 'f')


def _month_bounds(day):
    first = day.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return first, nxt - timedelta(days=1)


def _locked(db, day):
    first, last = _month_bounds(day)
    if db.scalar(select(LeaveMonthClose.id).where(LeaveMonthClose.year == day.year, LeaveMonthClose.month == day.month)):
        return 'leave_month_closed'
    if db.scalar(select(PayrollRun.id).where(PayrollRun.period_start <= last, PayrollRun.period_end >= first,
                                             PayrollRun.status.in_(('approved', 'closed')))):
        return 'payroll_approved'
    if db.scalar(select(AttendanceMonth.id).where(AttendanceMonth.period_start <= last,
                                                  AttendanceMonth.period_end >= first,
                                                  AttendanceMonth.status == 'approved')):
        return 'attendance_month_approved'
    return ''


def _in_service(db, employee, day):
    # Decided by the service period alone: an archived (left) employee is inside service for the
    # days they actually served, which the department-file requirement also counts.
    if employee is None:
        return False
    return db.scalar(select(EmployeeServicePeriod.id).where(
        EmployeeServicePeriod.employee_id == employee.id, EmployeeServicePeriod.start_date <= day,
        (EmployeeServicePeriod.end_date.is_(None)) | (EmployeeServicePeriod.end_date >= day))) is not None


def _punches(record):
    return [t for t in (record.first_clock_in, record.last_clock_out, record.program_clock_in,
                        record.program_clock_out, record.manual_clock_in, record.manual_clock_out) if t]


def _list(db, prep_sha, row, kind, actor, detail='', balance=None):
    day = date.fromisoformat(row['date'])
    record, created = create_mismatch_review_record(
        db, employee_id=row['employee_id'], work_date=day, comparison_id=prep_sha, kind=kind, code=row['code'],
        sheet=row['sheet'], cell=row['cell'], punches=[], actor=actor, reason=kind + (': ' + detail if detail else ''))
    if created and detail:
        notes = json.loads(record.review_notes)
        notes['detail'] = detail[:400]
        if balance:
            notes['balance'] = balance  # the screen shows these numbers in the user's language
        record.review_notes = json.dumps(notes, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return DayOutcome(row['employee_id'], day, row['code'], 'review', kind)


def _write_register(db, employee_id, day, code, actor, note=None):
    """Write the day's register value, replacing the value already there instead of refusing it.

    HR's job is to review the difference between the department file and the punch and to decide. The register holds
    one row per employee-day, so an insert-only write refused every decision on a day that already carried an entry:
    measured on df60bbe9, 279 of 279 open days were refused and the month could never be approved. The decision now
    replaces the effective value, and the value it replaced stays as provenance in the notes and in the audit line
    (11 Dec 2026).
    """
    first, last = _month_bounds(day)
    review = prepare_register_edit(db, RegisterEdit(employee_id, day, code, None, note, REGISTER_SOURCE, first, last))
    if review.issues:
        return review.issues
    existing = db.scalar(select(LeaveRegisterEntry).where(
        LeaveRegisterEntry.employee_id == employee_id, LeaveRegisterEntry.work_date == day))
    previous = None
    if existing is None:
        entry = LeaveRegisterEntry(employee_id=employee_id, work_date=day, code=code, certificate_attached=None,
                                   notes=note, source=REGISTER_SOURCE, recorded_by=actor)
        db.add(entry)
        db.flush()
    else:
        # '' is explicit present and NULL is unknown, so the replaced value is spelled, not formatted away.
        spelled = 'NULL' if existing.code is None else (existing.code or "''")
        previous = f'{spelled} ({existing.source})'
        replaced = f'HR decision replaced the register value {previous}'
        notes = ' · '.join(part for part in (existing.notes, replaced, note) if part)
        existing.code = code
        existing.notes = notes[:4000]
        existing.source = REGISTER_SOURCE
        existing.recorded_by = actor
        existing.revision = (existing.revision or 1) + 1
        entry = existing
        db.flush()
    db.add(AuditLog(actor=actor, action=AUTO_AUDIT_ACTION, entity_type='leave_register_entry',
                    entity_id=str(entry.id), new_value=f'{employee_id}|{day.isoformat()}|{code}',
                    old_value=previous, reason=AUDIT_REASON))
    db.flush()
    return ()


def auto_handle_returned_file(db, *, preparation, actor):
    """Apply one clean returned department file. Idempotent: same file again changes nothing."""
    rows = decode_receipt_evidence(preparation.evidence_json)
    sha = preparation.return_sha256
    result = AutoResult(preparation.id)
    employees = {e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_({r['employee_id'] for r in rows})))}
    holidays = set(db.scalars(select(LeaveHoliday.holiday_date)).all())
    excel_only = flagged_ids(db)  # people whose attendance comes from this file only, no fingerprint input
    for row in rows:
        day = date.fromisoformat(row['date'])
        eid, code = row['employee_id'], row['code']
        employee = employees.get(eid)
        if code is None:
            result.outcomes.append(_list(db, sha, dict(row, code=None), 'unknown_department_day', actor))
            continue
        lock = _locked(db, day)
        if lock:
            result.outcomes.append(DayOutcome(eid, day, code, 'refused', lock))
            continue
        if not _in_service(db, employee, day):
            result.outcomes.append(_list(db, sha, row, 'outside_service', actor))
            continue
        record = db.scalar(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.employee_id == eid, AttendanceDailyRecord.work_date == day))
        existing = db.scalar(select(LeaveRegisterEntry).where(
            LeaveRegisterEntry.employee_id == eid, LeaveRegisterEntry.work_date == day))
        if code == 'P' and eid in excel_only:
            # My judgment call: the file is the evidence. A P day needs no punch and writes no attendance record. It
            # writes the explicit present entry ('') in the leave register, so the employed-days check
            # (present + coded days) covers the day without HR attesting each one. Payroll lateness is zero for them.
            if existing is not None and existing.code:
                result.outcomes.append(_list(db, sha, row, 'register_differs', actor, 'register %s, file P' % existing.code))
            elif existing is not None:
                result.outcomes.append(DayOutcome(eid, day, 'P', 'unchanged', 'already registered'))
            else:
                issues = _write_register(db, eid, day, '', actor)
                if issues:
                    result.outcomes.append(_list(db, sha, row, 'register_blocked', actor, ','.join(issues)))
                else:
                    result.outcomes.append(DayOutcome(eid, day, 'P', 'auto', 'excel only'))
            continue
        if code == 'P':
            result.outcomes.append(_handle_p(db, sha, row, day, record, existing, actor))
            continue
        if existing is not None:
            if existing.code == code:
                result.outcomes.append(DayOutcome(eid, day, code, 'unchanged', 'already registered'))
            else:
                result.outcomes.append(_list(db, sha, row, 'register_differs', actor,
                                             'register %s, file %s' % (existing.code, code)))
            continue
        if record is not None and _punches(record) and eid not in excel_only:
            result.outcomes.append(_list(db, sha, row, 'leave_with_punch', actor))
            continue
        if (eid not in excel_only and code in ('A', 'S') and record is not None and record.fingerprint_import_batch_id is not None
                and record.status != 'rejected'):
            result.outcomes.append(_list(db, sha, row, 'leave_with_fingerprint_absence', actor))
            continue
        if code == 'H' and day not in holidays:
            result.outcomes.append(_list(db, sha, row, 'holiday_not_listed', actor))
            continue
        if code == 'A':
            basis = annual_balance_basis(db, eid)
            if basis['after'] < 0:
                result.outcomes.append(_list(db, sha, row, 'balance_not_enough', actor, balance_line(basis), balance_numbers(basis)))
                continue
        issues = _write_register(db, eid, day, code, actor)
        if issues:
            result.outcomes.append(_list(db, sha, row, 'register_blocked', actor, ','.join(issues)))
            continue
        result.outcomes.append(DayOutcome(eid, day, code, 'auto', AUDIT_REASON))
    db.add(AuditLog(actor=actor, action=IMPORT_AUDIT_ACTION, entity_type='department_workbook_preparation',
                    entity_id=str(preparation.id),
                    new_value=json.dumps({'auto': result.count('auto'), 'review': result.count('review'),
                                          'unchanged': result.count('unchanged'), 'refused': result.count('refused')}),
                    reason=AUDIT_REASON))
    db.flush()
    return result


def _handle_p(db, sha, row, day, record, existing, actor):
    eid = row['employee_id']
    if existing is not None and existing.code:
        return _list(db, sha, row, 'register_differs', actor, 'register %s, file P' % existing.code)
    if record is None or record.first_clock_in is None or record.last_clock_out is None:
        return _list(db, sha, row, 'presence_without_punch', actor)
    if record.status == 'approved':
        if existing is None:
            issues = _write_register(db, eid, day, '', actor)  # explicit present, so the month reconciles
            if issues:
                return _list(db, sha, row, 'register_blocked', actor, ','.join(issues))
        return DayOutcome(eid, day, 'P', 'unchanged', 'already approved')
    clean = (record.status in ('needs_review', 'ready_for_review') and record.last_clock_out > record.first_clock_in
             and record.scheduled_start_at is not None and record.scheduled_end_at is not None
             and not (record.review_notes or '').strip())
    if not clean:
        return _list(db, sha, row, 'presence_not_clean', actor)
    worked, basis = local_elapsed_minutes_detail(record.first_clock_in, record.last_clock_out)
    if basis == 'wall_fallback':
        # A shift that spans a Cairo clock change has two possible real durations, so the
        # 300-minute rule cannot decide it. HR reviews the day instead of the importer guessing.
        return _list(db, sha, row, 'presence_not_clean', actor,
                     'clock change on this day; %d minutes by wall clock, elapsed time uncertain' % worked)
    if worked <= SHORT_DAY_MAX_WORKED_MINUTES:  # ordinary late or early leave still auto-approves and deducts as usual
        return _list(db, sha, row, 'short_presence_day', actor, 'worked %d minutes' % worked)
    if existing is None:
        # Explicit present entry, as the older return-register flow wrote (present + coded days = employed days).
        issues = _write_register(db, eid, day, '', actor)
        if issues:
            return _list(db, sha, row, 'register_blocked', actor, ','.join(issues))
    approve_attendance_day(db, record_id=record.id, clock_in=record.first_clock_in,
                           clock_out=record.last_clock_out, actor=actor, reason=AUDIT_REASON)
    return DayOutcome(eid, day, 'P', 'auto', AUDIT_REASON)


def resolve_review_day(db, *, record_id, code, actor, reason, clock_in=None, clock_out=None):
    """HR decision on any open day: write the register entry (never a leave record) and close the row.

    Any open day reaches this, not only one a department file listed (11 Dec 2026): a workday with no punch had no
    route at all, so the month that held it could never be approved. A present day needs the two times HR is
    asserting and is approved through approve_attendance_day, so it carries worked minutes; the codes that mean the
    person did not work need no times. A coded day is marked rejected, which the month approval treats as resolved,
    so an unregistered day never blocks the month forever and never becomes U by itself.

    For a not-enough-balance A day, HR confirming A lands here: the register gets A (month earning spends it
    once; a negative balance is then HR's visible decision).
    """
    if code not in LEAVE_CODES and code != PRESENT_CODE and code not in REST_DAY_DECISIONS:
        raise ValueError('A register code is required.')
    if not reason or not reason.strip():
        raise ValueError('A reason is required.')
    record = db.get(AttendanceDailyRecord, record_id)
    if record is None or record.status not in ('needs_review', 'ready_for_review'):
        raise ValueError('The day is not open.')
    if _locked(db, record.work_date):
        raise ValueError('The month is closed or approved.')
    if code in REST_DAY_DECISIONS:
        # Work on a rest day. The decision is recorded so the item closes and the month can be approved, and nothing is
        # computed from it: the substitute for work on a rest day is Mo's number, never ours (Main, 11 Dec 2026).
        # Only a rest day takes it: a leave day with a punch is a question for Mo, not a decision this app invents.
        holiday = db.scalar(select(LeaveHoliday.id).where(LeaveHoliday.holiday_date == record.work_date)) is not None
        if not rest_day_decisions_apply(payload=notes_payload(record.review_notes), official_holiday=holiday):
            raise ValueError('The rest-day decisions apply to a rest day only.')
        record.status = 'rejected'
        note = f'; HR decision: work on a rest day, {code} ({reason.strip()})'
        record.review_notes = (record.review_notes or '') + note
        db.add(AuditLog(actor=actor, action='department_file_review_resolved', entity_type='attendance_daily_record',
                        entity_id=str(record.id), new_value=code, reason=reason.strip()))
        db.flush()
        return record
    if code == PRESENT_CODE:
        if clock_in is None or clock_out is None:
            raise ValueError('A present day needs a clock in and a clock out.')
        approve_attendance_day(db, record_id=record.id, clock_in=clock_in, clock_out=clock_out,
                               actor=actor, reason=reason.strip())
        # The register still records the day as worked, as the department file flow expects; an entry that is
        # already there is the same statement and is left alone.
        note = ('HR manual present: ' + reason.strip())[:400]
        # One path for a present day and a coded day: the register holds one row per employee-day, so a value already
        # there is replaced by the decision instead of refusing it (11 Dec 2026).
        issues = _write_register(db, record.employee_id, record.work_date, '', actor, note=note)
        if issues:
            raise ValueError('Register blocked: ' + ','.join(issues))
    else:
        issues = _write_register(db, record.employee_id, record.work_date, code, actor, note=reason.strip()[:400])
        if issues:
            raise ValueError('Register blocked: ' + ','.join(issues))
        record.status = 'rejected'
        record.review_notes = (record.review_notes or '') + '; HR decision: register %s, %s' % (code, reason.strip())
    db.add(AuditLog(actor=actor, action='department_file_review_resolved', entity_type='attendance_daily_record',
                    entity_id=str(record.id), new_value=code, reason=reason.strip()))
    db.flush()
    return record
