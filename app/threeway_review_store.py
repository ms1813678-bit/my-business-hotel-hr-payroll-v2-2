"""Three-source review, pass and open-item count (U10).

Mo, 4 Dec 2026 18:10: attendance and leave come from three sources. Fingerprint is primary, the shift schedule with
leaves is second, the department managers' Excel is third, and management has no schedule. A day the sources agree on is
approved automatically; a day where any two differ is listed for HR with the reason and the difference; HR may pass a
listed day with a reason. The system never creates shifts: it links, verifies and reviews.

Storage, without a new table (only U1 and U19 add migrations): a run writes one audit row for the month, every listed
day writes one audit row carrying its verdict (employee, date, issues, verdict hash), and a pass writes one more audit
row naming the listing it resolved together with HR's reason. Attendance approvals go through the existing writer
(app.attendance_workflow.approve_attendance_day), so there is still exactly one payroll path and nothing is deleted.

A day is resolved when its attendance record is approved or rejected, or when a pass row names the listing that listed
it. open_item_count() counts unresolved listed days, one per employee-day, and returns zero for a month that has no
verdicts at all (U11's payroll gate depends on exactly that).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, timezone

from sqlalchemy import select

from app.attendance_workflow import approve_attendance_day
from app.shift_matching import effective_bounds
from app.models import (
    CAIRO_TZ,
    AttendanceDailyRecord,
    AttendanceMonth,
    AuditLog,
    Employee,
    LeaveHoliday,
    LeaveMonthClose,
    PayrollRun,
    ShiftPattern,
)
from app.threeway_types import SOURCES, Verdict

# The skip reasons that leave a day open for HR, and so must be listed rather than only counted in the run summary.
LISTABLE_SKIP_REASONS = frozenset({
    # Every code approve_attendance_rest_day raises, plus the review's own "no row to approve". A new writer code that
    # is not here would go back to being counted and never listed, so tests/test_threeway_review.py parses the writer
    # and fails when a code is missing (Main, 11 Dec 2026).
    "attendance_approving_admin_required",
    "attendance_approval_reason_required",
    "attendance_daily_record_not_found",
    "attendance_daily_record_already_approved",
    "attendance_daily_record_not_reviewable",
    "attendance_rest_day_has_punches",
    "attendance_rest_day_not_a_rest_day",
    "attendance_rest_day_is_a_leave_day",
    "auto_approval_no_attendance_day",
})

RUN_ACTION = "threeway_review_run"
LISTED_ACTION = "threeway_review_listed"
PASSED_ACTION = "threeway_review_passed"
NOTE_SOURCE = "threeway_review"
PASS_SOURCE = "threeway_review_pass"

# Audit reasons. Arabic like the rest of the audit trail; the AR/EN/ZH wording is in app/threeway_review_routes.py TEXT.
RUN_REASON = "مراجعة المصادر الثلاثة"
LISTING_REASON = "مراجعة المصادر الثلاثة"
AUTO_REASON = "اعتماد تلقائي: المصادر متطابقة"
AUTO_REST_REASON = "اعتماد تلقائي: المصادر متطابقة — يوم راحة"

RESOLVED_STATUSES = ("approved", "rejected")
OPEN_STATUSES = ("ready_for_review", "needs_review")


@dataclass
class RunResult:
    period_start: date
    period_end: date
    run_id: int | None = None
    digest: str = ""
    verdicts: int = 0
    auto: int = 0
    approved: int = 0
    skipped: int = 0
    review: int = 0
    listed: int = 0
    resolved_earlier: int = 0
    skip_reasons: dict = field(default_factory=dict)

    def counts(self):
        return {
            "verdicts": self.verdicts, "auto": self.auto, "approved": self.approved, "skipped": self.skipped,
            "review": self.review, "listed": self.listed, "resolved_earlier": self.resolved_earlier,
            "skip_reasons": dict(sorted(self.skip_reasons.items())),
        }


# ---------------------------------------------------------------- contracts (stubbed in tests until merged)


def default_adapters():
    """The three adapters, by the names docs/THREEWAY_CONTRACTS.md fixes. Missing modules are one clear refusal."""
    try:
        from app.threeway_adapter_department import facts_for_month as department
        from app.threeway_adapter_fingerprint import facts_for_month as fingerprint
        from app.threeway_adapter_schedule import facts_for_month as schedule
    except ImportError as exc:
        raise ValueError("threeway_review_unavailable") from exc
    return {"fingerprint": fingerprint, "schedule": schedule, "department": department}


def default_comparator():
    try:
        from app.threeway_compare import compare_day
    except ImportError as exc:
        raise ValueError("threeway_review_unavailable") from exc
    return compare_day


def describe_issue(code, sources, difference):
    """The sentence for one issue, in Arabic, which is the catalog key the page translates.

    The difference itself is not appended here: it is rendered as its own translatable label plus a language-neutral
    value, so an English or Chinese page carries no Arabic sentence inside it.
    """
    try:
        from app.threeway_text import describe
        from app.threeway_types import Issue
    except ImportError:
        return code
    return describe(Issue(code=code, sources=tuple(sources), difference=dict(difference)), "ar").split("\n")[0]


def difference_rows(sources, difference):
    """(Arabic source label, value) pairs for the difference line, in the issue's own source order."""
    from app.threeway_text import source_label
    rows = []
    for source in sources or ():
        label = source_label(source)
        if not label:
            continue
        value = dict(difference or {}).get(source)
        if value is None:
            continue
        rows.append((label, str(value)))
    return rows


def verdict_hash(verdict: Verdict) -> str:
    """The one identity of a verdict, so a pass can name exactly what HR resolved."""
    payload = {
        "employee_id": verdict.employee_id,
        "work_date": verdict.work_date.isoformat(),
        "status": verdict.status,
        "sources_present": list(verdict.sources_present),
        "issues": [{"code": issue.code, "sources": list(issue.sources),
                    "difference": dict(sorted(dict(issue.difference).items()))} for issue in verdict.issues],
    }
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- the run


def _month_scan(db, period_start, period_end, adapters, comparator):
    """The three sources read once, then one verdict per employee-day. Reads only: nothing is approved or listed."""
    facts = {}
    for name in SOURCES:
        adapter = adapters.get(name)
        if adapter is None:
            raise ValueError("threeway_review_unavailable")
        facts[name] = adapter(db, period_start, period_end) or {}

    records = _records(db, period_start, period_end)
    patterns = _patterns(db, records)
    # The official holidays HR recorded for the month. A holiday is known by its date, so it is a rest day whatever
    # the schedule says - and it is never the same thing as a month with no schedule, which is a setup problem
    # (Main, 11 Dec 2026).
    holidays = set(db.scalars(select(LeaveHoliday.holiday_date).where(
        LeaveHoliday.holiday_date >= period_start, LeaveHoliday.holiday_date <= period_end)).all())
    keys = sorted({key for table in facts.values() for key in table})
    employees = _employees(db, {employee_id for employee_id, _day in keys})
    scheduled = _employees_with_schedule(db, facts.get("schedule", {}), set(employees))
    department_patterns = _pattern_dicts(db, employees)

    verdicts = {}
    for employee_id, work_date in keys:
        record = records.get((employee_id, work_date))
        pattern = patterns.get(record.shift_pattern_id) if record is not None and record.shift_pattern_id else None
        bounds = _bounds_for(pattern, employees.get(employee_id), department_patterns)
        context = _context(employee_id, work_date, employee_id in scheduled, bounds,
                           official_holiday=work_date in holidays)
        verdicts[(employee_id, work_date)] = comparator(
            context, facts["fingerprint"].get((employee_id, work_date)),
            facts["schedule"].get((employee_id, work_date)),
            facts["department"].get((employee_id, work_date)))
    return verdicts, records, facts


def month_verdicts(db, *, period_start, period_end, adapters=None, comparator=None):
    """Every employee-day's verdict for the month, read only.

    One rule for the comparator and its inputs, so a caller that only needs the verdicts - the leave register asking
    whether a day matched - reads exactly what the month review reads, and neither can drift from the other.
    """
    _require_period(period_start, period_end)
    adapters = default_adapters() if adapters is None else adapters
    compare_day = default_comparator() if comparator is None else comparator
    verdicts, _records_by_day, _facts = _month_scan(db, period_start, period_end, adapters, compare_day)
    return verdicts


def run_month_review(db, *, period_start, period_end, actor, adapters=None, comparator=None):
    """Compare the three sources for one month, approve the matching days, list the differing ones."""
    _require_period(period_start, period_end)
    actor_name = _require_actor(actor)
    lock = month_lock(db, period_start, period_end)
    if lock:
        raise ValueError("threeway_review_month_locked")
    adapters = default_adapters() if adapters is None else adapters
    compare_day = default_comparator() if comparator is None else comparator
    verdicts, records, facts = _month_scan(db, period_start, period_end, adapters, compare_day)
    result = RunResult(period_start=period_start, period_end=period_end)
    hashes = []
    pending_listing = []
    for (employee_id, work_date), verdict in sorted(verdicts.items()):
        record = records.get((employee_id, work_date))
        result.verdicts += 1
        hashes.append(verdict_hash(verdict))
        if verdict.status == "auto":
            result.auto += 1
            outcome = _approve_auto(db, record=record, fingerprint=facts["fingerprint"].get((employee_id, work_date)),
                                    actor=actor_name)
            if outcome == "approved":
                result.approved += 1
            else:
                result.skipped += 1
                result.skip_reasons[outcome] = result.skip_reasons.get(outcome, 0) + 1
                if outcome in LISTABLE_SKIP_REASONS:
                    # The day was not approved and it still needs HR. It is listed with the writer's own refusal as its
                    # issue, so the open count, the review list and the screen carry the same day and the same reason
                    # instead of a skip that only a run summary mentions (Main, 11 Dec 2026).
                    pending_listing.append((record, verdict, outcome))
            continue
        result.review += 1
        if record is not None and record.status in RESOLVED_STATUSES:
            # Already approved or rejected: HR resolved this day before, so it is never listed twice.
            result.resolved_earlier += 1
            continue
        pending_listing.append((record, verdict, None))

    result.digest = hashlib.sha256("\n".join(sorted(hashes)).encode("utf-8")).hexdigest()
    result.listed = len(pending_listing)
    run = AuditLog(
        actor=actor_name, action=RUN_ACTION, entity_type="attendance_month",
        entity_id=period_start.isoformat(),
        new_value=_canonical({"source": NOTE_SOURCE, "period_start": period_start.isoformat(),
                              "period_end": period_end.isoformat(), "digest": result.digest, **result.counts()}),
        reason=RUN_REASON,
    )
    db.add(run)
    db.flush()
    result.run_id = run.id
    for record, verdict, skip_reason in pending_listing:
        _list_day(db, record=record,
                  payload=_listing_payload(run.id, period_start, period_end, verdict, skip_reason=skip_reason),
                  actor=actor_name)
    db.flush()
    return result


def _approve_auto(db, *, record, fingerprint, actor):
    """Approve a matching day through the existing attendance writer, with the fingerprint's times."""
    if record is None:
        return "auto_approval_no_attendance_day"
    if record.status in RESOLVED_STATUSES:
        return "already_resolved"
    if record.status not in OPEN_STATUSES:
        return "not_reviewable"
    clock_in = getattr(fingerprint, "clock_in", None)
    clock_out = getattr(fingerprint, "clock_out", None)
    if clock_in is None or clock_out is None or clock_out <= clock_in:
        # A matching rest day has no punch and no times: it is approved as a rest day, with nothing invented. The
        # writer refuses a day that is not a recorded rest day or that carries any punch, and its refusal becomes the
        # skip reason the month screen shows instead of a silent "no_fingerprint_times" (Main, 11 Dec 2026).
        from app.attendance_workflow import approve_attendance_rest_day

        try:
            approve_attendance_rest_day(db, record_id=record.id, actor=actor, reason=AUTO_REST_REASON)
        except ValueError as refusal:
            return str(refusal)
        return "approved"
    approve_attendance_day(db, record_id=record.id, clock_in=clock_in, clock_out=clock_out, actor=actor,
                           reason=AUTO_REASON)
    return "approved"


def _listing_payload(run_id, period_start, period_end, verdict, skip_reason=None):
    issues = [{"code": issue.code, "sources": list(issue.sources),
               "difference": dict(issue.difference)} for issue in verdict.issues]
    if skip_reason is not None:
        # The sources agreed and the writer still refused: the refusal is the reason HR reads on the row.
        issues.append({"code": skip_reason, "sources": list(verdict.sources_present), "difference": {}})
    return {
        "source": NOTE_SOURCE,
        "run_id": run_id,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "employee_id": verdict.employee_id,
        "work_date": verdict.work_date.isoformat(),
        "sources_present": list(verdict.sources_present),
        "issues": issues,
        "verdict_hash": verdict_hash(verdict),
    }


def _list_day(db, *, record, payload, actor):
    """List one differing day. A row that already carries its own evidence is referenced, never rewritten."""
    if record is None:
        record = AttendanceDailyRecord(employee_id=payload["employee_id"], work_date=date.fromisoformat(payload["work_date"]),
                                       status="needs_review", review_notes=_canonical(payload))
        db.add(record)
        db.flush()
    if any(issue.get("code") == "schedule_off_or_leave_but_punched" for issue in payload.get("issues", [])):
        # The schedule calls this day rest or leave and it carries punches. Payroll charges no lateness against it
        # until HR reviews the day (Instinct, 10 Dec 2026).
        record.schedule_source = "schedule_off_conflict"
        if record.status != "approved":
            record.status = "needs_review"
        db.flush()
    audit = AuditLog(actor=actor, action=LISTED_ACTION, entity_type="attendance_daily_record",
                     entity_id=str(record.id), new_value=_canonical(payload), reason=LISTING_REASON)
    db.add(audit)
    db.flush()
    return audit


# ---------------------------------------------------------------- reading the review list


def open_item_count(db, period_start, period_end):
    """Unresolved listed days in the range, one per employee-day. Read-only, no side effects (U11's gate)."""
    _require_period(period_start, period_end)
    items = _items(db, period_start, period_end, only_open=True, limit=None)
    return len({(item["employee_id"], item["date"]) for item in items})


def list_review_days(db, *, period_start, period_end, include_resolved=False, limit=200):
    """The review list: one row per employee-day, with each issue's reason and difference."""
    items = _items(db, period_start, period_end, only_open=not include_resolved, limit=limit)
    employees = _employees(db, {item["employee_id"] for item in items if isinstance(item["employee_id"], int)})
    for item in items:
        employee = employees.get(item["employee_id"])
        item["employee_code"] = employee.code if employee is not None else ""
        item["employee_name"] = employee.full_name if employee is not None else ""
    return items


def last_run(db, period_start, period_end):
    """The newest run for the month, for the screen's summary line."""
    row = db.scalars(select(AuditLog).where(
        AuditLog.action == RUN_ACTION, AuditLog.entity_type == "attendance_month",
        AuditLog.entity_id == period_start.isoformat()).order_by(AuditLog.id.desc()).limit(1)).first()
    if row is None:
        return None
    payload = _load_payload(row.new_value) or {}
    summary = {"id": row.id, "actor": row.actor, "at": _local(row.created_at)}
    for key in ("verdicts", "auto", "approved", "skipped", "review", "listed", "resolved_earlier", "skip_reasons"):
        summary[key] = payload.get(key, 0)
    return summary


def _items(db, period_start, period_end, *, only_open, limit=200):
    rows = _listing_rows(db, period_start, period_end)
    if not rows:
        return []
    record_ids = []
    for row, _payload in rows:
        record_id = _as_int(row.entity_id)
        if record_id is not None:
            record_ids.append(record_id)
    records = _records_by_id(db, record_ids)
    passed = _passed_item_ids(db, record_ids)
    newest = {}
    for row, payload in rows:
        record = records.get(_as_int(row.entity_id))
        resolved = (record is None or record.status in RESOLVED_STATUSES or row.id in passed)
        if only_open and resolved:
            continue
        item = _item(row, payload, resolved)
        newest[(item["employee_id"], item["date"])] = item
    items = sorted(newest.values(), key=lambda item: (str(item["date"]), item["employee_id"] or 0))
    return items if limit is None else items[:limit]


def _item(row, payload, resolved):
    issues = []
    for raw in payload.get("issues") or []:
        code = raw.get("code")
        sources = tuple(raw.get("sources") or ())
        difference = dict(raw.get("difference") or {})
        issues.append({"code": code, "sources": sources, "difference": difference,
                       "reason": describe_issue(code, sources, difference),
                       "difference_rows": difference_rows(sources, difference)})
    return {"id": row.id, "employee_id": payload.get("employee_id"), "date": payload.get("work_date"),
            "issues": issues, "sources_present": tuple(payload.get("sources_present") or ()),
            "verdict_hash": payload.get("verdict_hash", ""), "resolved": resolved,
            "listed_at": _local(row.created_at), "listed_by": row.actor}


def _listing_rows(db, period_start, period_end):
    marker = '"period_start":"' + period_start.isoformat() + '"' 
    rows = db.scalars(select(AuditLog).where(
        AuditLog.action == LISTED_ACTION, AuditLog.new_value.like("%" + marker + "%")).order_by(AuditLog.id)).all()
    found = []
    for row in rows:
        payload = _load_payload(row.new_value)
        if payload is None or payload.get("source") != NOTE_SOURCE:
            continue
        if payload.get("period_start") != period_start.isoformat():
            continue
        if payload.get("period_end") != period_end.isoformat():
            continue
        found.append((row, payload))
    return found


def _passed_item_ids(db, record_ids):
    if not record_ids:
        return set()
    rows = db.scalars(select(AuditLog).where(
        AuditLog.action == PASSED_ACTION, AuditLog.entity_type == "attendance_daily_record",
        AuditLog.entity_id.in_([str(record_id) for record_id in record_ids])).order_by(AuditLog.id)).all()
    passed = set()
    for row in rows:
        payload = _load_payload(row.new_value)
        if payload is not None and payload.get("source") == PASS_SOURCE:
            item_id = _as_int(payload.get("item_id"))
            if item_id is not None:
                passed.add(item_id)
    return passed


# ---------------------------------------------------------------- HR passing one listed day


def pass_review_item(db, *, item_id, reason, actor):
    """HR passes one listed day with a reason. The day is approved with the fingerprint's times; nothing is deleted."""
    actor_name = _require_actor(actor)
    text = (reason or "").strip()
    if len(text) < 3:
        raise ValueError("threeway_review_pass_reason_required")
    item = db.get(AuditLog, item_id) if isinstance(item_id, int) else None
    if item is None or item.action != LISTED_ACTION:
        raise ValueError("threeway_review_item_not_found")
    payload = _load_payload(item.new_value)
    if payload is None or payload.get("source") != NOTE_SOURCE:
        raise ValueError("threeway_review_item_not_found")
    record_id = _as_int(item.entity_id)
    record = db.get(AttendanceDailyRecord, record_id, populate_existing=True) if record_id is not None else None
    if record is None:
        raise ValueError("threeway_review_item_not_found")
    if _passed_row(db, record.id, item_id) is not None:
        raise ValueError("threeway_review_item_already_passed")
    if record.status in RESOLVED_STATUSES:
        raise ValueError("threeway_review_day_already_resolved")
    if record.status not in OPEN_STATUSES:
        raise ValueError("threeway_review_day_not_reviewable")
    clock_in, clock_out = record.first_clock_in, record.last_clock_out
    if clock_in is None or clock_out is None or clock_out <= clock_in:
        raise ValueError("threeway_review_day_without_fingerprint_times")
    approve_attendance_day(db, record_id=record.id, clock_in=clock_in, clock_out=clock_out, actor=actor_name,
                           reason=text)
    db.add(AuditLog(
        actor=actor_name, action=PASSED_ACTION, entity_type="attendance_daily_record", entity_id=str(record.id),
        new_value=_canonical({"source": PASS_SOURCE, "item_id": item_id, "run_id": payload.get("run_id"),
                              "verdict_hash": payload.get("verdict_hash"), "employee_id": record.employee_id,
                              "work_date": record.work_date.isoformat(),
                              "issues": payload.get("issues") or []}),
        reason=text,
    ))
    db.flush()
    return {"item_id": item_id, "record_id": record.id, "employee_id": record.employee_id,
            "work_date": record.work_date, "verdict_hash": payload.get("verdict_hash", "")}


def _passed_row(db, record_id, item_id):
    rows = db.scalars(select(AuditLog).where(
        AuditLog.action == PASSED_ACTION, AuditLog.entity_type == "attendance_daily_record",
        AuditLog.entity_id == str(record_id)).order_by(AuditLog.id)).all()
    for row in rows:
        payload = _load_payload(row.new_value)
        if payload is not None and payload.get("source") == PASS_SOURCE and _as_int(payload.get("item_id")) == item_id:
            return row
    return None


# ---------------------------------------------------------------- helpers


def month_lock(db, period_start, period_end):
    """The same three locks department-file handling refuses: a closed leave month, an approved payroll run, an
    approved attendance month (app/department_file_auto._locked). Empty when the month is open."""
    if db.scalar(select(LeaveMonthClose.id).where(
            LeaveMonthClose.year == period_start.year, LeaveMonthClose.month == period_start.month)):
        return "leave_month_closed"
    if db.scalar(select(PayrollRun.id).where(
            PayrollRun.period_start <= period_end, PayrollRun.period_end >= period_start,
            PayrollRun.status.in_(("approved", "closed")))):
        return "payroll_approved"
    if db.scalar(select(AttendanceMonth.id).where(
            AttendanceMonth.period_start <= period_end, AttendanceMonth.period_end >= period_start,
            AttendanceMonth.status == "approved")):
        return "attendance_month_approved"
    return ""


def _pattern_dicts(db, employees):
    """The active shift patterns of every department the month touches, in the shape app.shift_matching reads."""
    department_ids = {employee.department_id for employee in employees.values() if employee is not None}
    if not department_ids:
        return {}
    rows = db.scalars(select(ShiftPattern).where(ShiftPattern.department_id.in_(department_ids),
                                                ShiftPattern.active.is_(True))).all()
    out: dict[int, list[dict]] = {}
    for pattern in rows:
        out.setdefault(pattern.department_id, []).append({
            "id": pattern.id, "name": pattern.name, "start_time": pattern.start_time,
            "match_before_minutes": pattern.match_before_minutes,
            "match_after_minutes": pattern.match_after_minutes})
    return out


def _bounds_for(pattern, employee, department_patterns):
    """The bounds the comparator uses: the shift's own margins, trimmed by its neighbouring starts.

    app.shift_matching already does that trimming when it reads a punch, so the review screen takes the same numbers;
    otherwise one punch could belong to one shift for the matcher and to another for the review.
    """
    if pattern is None or employee is None:
        return None, None
    siblings = department_patterns.get(employee.department_id) or []
    own = next((item for item in siblings if item["id"] == pattern.id), None)
    if own is None or own["start_time"] is None or own["match_before_minutes"] is None or own["match_after_minutes"] is None:
        return None, None
    try:
        return effective_bounds(own, siblings)
    except ValueError:
        return None, None


def _context(employee_id, work_date, has_schedule, bounds, *, official_holiday=False):
    from app.threeway_types import DayContext
    before, after = bounds
    return DayContext(employee_id=employee_id, work_date=work_date, has_schedule=has_schedule,
                      match_before_minutes=before, match_after_minutes=after,
                      official_holiday=official_holiday)


def _employees_with_schedule(db, schedule_facts, employee_ids):
    """Who the shift schedule must speak for.

    One source of truth for the department kinds: app.schedule_month_view.db_kind_resolver, the same map the month
    coverage view uses (Mo, 4 Dec 2026: housekeeping and reception weekly, security monthly, everything else, management
    included, has no schedule). An employee the schedule adapter already returned a day for counts as covered either way.
    """
    from app.schedule_month_view import MONTHLY, WEEKLY, db_kind_resolver

    covered = {employee_id for employee_id, _day in schedule_facts}
    remaining = set(employee_ids) - covered
    if not remaining:
        return covered
    rows = db.execute(select(Employee.id, Employee.department_id).where(Employee.id.in_(remaining))).all()
    kinds: dict[int, str] = {}
    for employee_id, department_id in rows:
        if department_id is None:
            continue
        if department_id not in kinds:
            kinds[department_id] = db_kind_resolver(db, department_id)
        if kinds[department_id] in (WEEKLY, MONTHLY):
            covered.add(employee_id)
    return covered


def _records(db, period_start, period_end):
    rows = db.scalars(select(AttendanceDailyRecord).where(
        AttendanceDailyRecord.work_date >= period_start,
        AttendanceDailyRecord.work_date <= period_end)).all()
    return {(row.employee_id, row.work_date): row for row in rows}


def _records_by_id(db, record_ids):
    if not record_ids:
        return {}
    rows = db.scalars(select(AttendanceDailyRecord).where(AttendanceDailyRecord.id.in_(set(record_ids)))).all()
    return {row.id: row for row in rows}


def _patterns(db, records):
    ids = {row.shift_pattern_id for row in records.values() if row.shift_pattern_id is not None}
    if not ids:
        return {}
    return {pattern.id: pattern for pattern in db.scalars(select(ShiftPattern).where(ShiftPattern.id.in_(ids))).all()}


def _employees(db, employee_ids):
    if not employee_ids:
        return {}
    return {employee.id: employee for employee in db.scalars(
        select(Employee).where(Employee.id.in_(set(employee_ids)))).all()}


def _require_period(period_start, period_end):
    if not isinstance(period_start, date) or not isinstance(period_end, date):
        raise TypeError("threeway_review_period_required")
    if period_end < period_start:
        raise ValueError("threeway_review_period_invalid")


def _require_actor(actor):
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("threeway_review_actor_required")
    return actor.strip()


def _local(moment):
    """Audit timestamps are stored in UTC; HR reads Cairo wall-clock time."""
    if moment is None:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(CAIRO_TZ).strftime("%Y-%m-%d %H:%M")


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _load_payload(raw):
    if not isinstance(raw, str):
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None
