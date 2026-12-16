"""Payroll lifecycle and calculations using the approved HR policy."""
import json
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from sqlalchemy import bindparam, delete, func, insert, or_, select, update
from sqlalchemy.orm import Session

from app.payment_methods import PAYMENT_METHODS
from app.print_amounts import printed_pounds
from app.ar_translit import latin_name, transliterate
from app.models import CAIRO_TZ, PayrollReviewFigure, utcnow
from app.models import (
    AdvanceInstallment,
    AdvanceRequest,
    AttendanceDailyRecord,
    AttendanceMonth,
    AuditLog,
    Department,
    Employee,
    EmployeeChange,
    EmployeeServicePeriod,
    LeaveRecord,
    LeaveType,
    PayrollItem,
    PayrollPayment,
    PayrollRun,
    StaffAction,
)
from app.absence_weight_service import absence_days_for_period
from app.lateness_permission_service import (  # noqa: F401 - the single-employee loaders stay importable here
    load_lateness_permissions,
    load_lateness_permissions_bulk,
    load_lateness_waivers,
    load_lateness_waivers_bulk,
)
from app.payroll_math import (absence_days_in_month, absence_deduction, absence_deduction_for_days, money,
                              overtime_amount, overtime_hourly_rate)
from app.lateness_rules import month_lateness_limits


MANUAL_ITEM_FIELDS = {
    "attendance_bonus",
    "performance_bonus",
    "occupancy_bonus",
    "overtime_hours",
    "other_bonus",
    "absence_days",
    "lateness_deduction",
    "insurance_share",
    "taxes",
    "other_deductions",
    "note",
}


def payroll_period(year: int, month: int) -> tuple[date, date, date]:
    if month < 1 or month > 12:
        raise ValueError("Invalid payroll month.")
    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])
    if month == 12:
        pay_date = date(year + 1, 1, 5)
    else:
        pay_date = date(year, month + 1, 5)
    return start, end, pay_date


def _dept_attr(db, department_id, attr):
    department = db.get(Department, department_id) if department_id is not None else None
    return getattr(department, attr) if department is not None else None


def _audit(db: Session, *, actor: str, action: str, entity_type: str, entity_id: str,
           old_value: str | None, new_value: str | None, reason: str) -> None:
    db.add(AuditLog(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_value=old_value,
        new_value=new_value,
        reason=reason,
    ))


def _active_day_set(periods: list[EmployeeServicePeriod], start: date, end: date) -> set:
    days = set()
    for period in periods:
        period_start = max(start, period.start_date)
        period_end = min(end, period.end_date or end)
        if period_end < period_start:
            continue
        for offset in range((period_end - period_start).days + 1):
            days.add(period_start.fromordinal(period_start.toordinal() + offset))
    return days


def expected_base_salary(db: Session, employee_id: int, snapshot_basic: Decimal, changes: list, start: date, end: date) -> Decimal:
    """Base salary the item should carry for the month (service-period days, basic changes prorated by day)."""
    periods = db.scalars(
        select(EmployeeServicePeriod).where(
            EmployeeServicePeriod.employee_id == employee_id,
            EmployeeServicePeriod.start_date <= end,
            or_(EmployeeServicePeriod.end_date.is_(None), EmployeeServicePeriod.end_date >= start),
        ).order_by(EmployeeServicePeriod.start_date)
    ).all()
    days_in_month = monthrange(start.year, start.month)[1]
    basic_changes = [c for c in changes if c.field_name == "basic_salary" and start < c.effective_date <= end]
    active = _active_day_set(periods, start, end)
    if basic_changes:
        return _prorated_base_by_calendar_days(snapshot_basic, basic_changes, active, start, days_in_month)
    return money(snapshot_basic * Decimal(len(active)) / Decimal(days_in_month))


def _active_days(periods: list[EmployeeServicePeriod], start: date, end: date) -> int:
    return len(_active_day_set(periods, start, end))


def _prorated_base_by_calendar_days(
    snapshot_basic: Decimal, basic_changes: list, active_days: set, start: date, days_in_month: int
) -> Decimal:
    """Base salary when basic_salary changes inside the month: each active calendar day is paid at the
    rate in force on that day, then divided by the days of the month (same divisor as an unchanged month).
    Prorate a mid-month salary change by calendar days (a design note, not an approval record)."""
    ordered = sorted(basic_changes, key=lambda c: (c.effective_date, c.id))
    total = Decimal("0")
    for day in active_days:
        rate = snapshot_basic
        for change in ordered:
            if change.effective_date <= day:
                rate = _coerce_employee_history_value("basic_salary", change.new_value)
        total += rate
    return money(total / Decimal(days_in_month))


def _absence_rate_by_day(snapshot_basic: Decimal, basic_changes: list, day_weights: dict) -> dict:
    """Each absent day priced at the basic salary in force on that day, times the day's weight.

    A month whose basic salary changes has two prices; charging every absent day at one of them is wrong
    whichever one is picked, so the days are priced where they fall.
    """
    ordered = sorted(basic_changes, key=lambda c: (c.effective_date, c.id))
    priced = {}
    for day, weight in day_weights.items():
        rate = snapshot_basic
        for change in ordered:
            if change.effective_date <= day:
                rate = _coerce_employee_history_value("basic_salary", change.new_value)
        priced[day] = rate * Decimal(weight)
    return priced


def _coerce_employee_history_value(field_name: str, value):
    if value is None:
        return None
    try:
        if field_name in {"basic_salary", "daily_hours"}:
            result = Decimal(str(value))
            if not result.is_finite():
                # A control-flow signal, not a message: the except below turns it into the sentence the reader gets.
                raise ArithmeticError
            return result
        if field_name in {"department_id", "branch_id"}:
            return int(value)
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise ValueError(
            f"Employee change history for {field_name} is malformed; "
            "reconcile the employee change history before payroll."
        ) from exc
    return str(value)


def _employee_snapshot_on_date(
    db: Session,
    employee: Employee,
    effective_date: date,
    changes: list[EmployeeChange] | None = None,
) -> tuple[dict, list[EmployeeChange]]:
    """Resolve profile values as of a date by reversing later effective changes.

    Employee rows hold the latest entered value. Payroll must not silently use a
    later-effective salary, hours, department, position, or name for an earlier
    month. Inconsistent/out-of-order audit history fails closed.

    changes is the employee's change history in the order this function expects
    (effective_date desc, id desc); a payroll close passes the rows it already
    loaded for every employee instead of querying them one employee at a time.
    """
    if changes is None:
        changes = db.scalars(
            select(EmployeeChange)
            .where(EmployeeChange.employee_id == employee.id)
            .order_by(EmployeeChange.effective_date.desc(), EmployeeChange.id.desc())
        ).all()
    by_field: dict[str, list[EmployeeChange]] = {}
    for change in changes:
        by_field.setdefault(change.field_name, []).append(change)

    snapshot = {}
    for field_name in ("full_name", "department_id", "position", "basic_salary", "daily_hours"):
        value = _coerce_employee_history_value(field_name, getattr(employee, field_name))
        for change in by_field.get(field_name, []):
            expected = _coerce_employee_history_value(field_name, change.new_value)
            if value != expected:
                from app.payroll_blockers import EmployeeHistoryInconsistent
                raise EmployeeHistoryInconsistent(
                    f"Employee #{employee.id} has inconsistent effective-date history for "
                    f"{field_name}; reconcile the employee change history before payroll.",
                    employee=employee.full_name, emp_code=employee.code,
                )
            if change.effective_date > effective_date:
                value = _coerce_employee_history_value(field_name, change.old_value)
            else:
                break
        snapshot[field_name] = value
    return snapshot, changes


def lateness_is_chargeable(record) -> bool:
    """The one rule: lateness is charged only against a shift a schedule assigned.

    "inferred" (a window the punch itself suggested), "schedule_off_conflict" (a day the schedule calls rest or leave
    that carries punches) and NULL (a row from before the source existed) all charge nothing. Every reader that shows
    a lateness figure calls this, so the assistant and payroll can never disagree (Instinct, 10 Dec 2026).
    """
    return getattr(record, "schedule_source", None) == "schedule"


UNKNOWN_SHIFT_SOURCE_NOTE = "shift_source_unknown"


def _note_unknown_shift_source(record) -> None:
    """Leave the reason on a day whose window has no recorded source, so the minutes it lost stay visible."""
    if getattr(record, "schedule_source", None) is not None or getattr(record, "scheduled_start_at", None) is None:
        return
    notes = getattr(record, "review_notes", None) or ""
    if UNKNOWN_SHIFT_SOURCE_NOTE in notes:
        return
    try:
        record.review_notes = "; ".join(filter(None, [notes, UNKNOWN_SHIFT_SOURCE_NOTE]))
    except AttributeError:
        return   # a plain object a test built: nothing to write the reason on
    from sqlalchemy.orm import object_session

    session = object_session(record) if hasattr(record, "_sa_instance_state") else None
    if session is not None:
        session.add(record)


def record_late_early_minutes(record) -> tuple[int, int]:
    """Whole minutes late at arrival and early at departure for one daily record (seconds dropped).

    Lateness is measured against a shift the schedule assigned. A window inferred from the punch itself is not a
    schedule: charging it bills the employee for arriving at the hour the inference was derived from - a Reception
    punch at 09:00 matches the 07:00 shift because 120 minutes is the matching window, so the day cost two hours for
    arriving at nine (Instinct, 10 Dec 2026). A day the schedule calls rest or leave keeps its punches and takes no
    lateness until HR reviews it. A row written before the column carries no source and keeps the behaviour it was
    paid on.
    """
    if not lateness_is_chargeable(record):
        _note_unknown_shift_source(record)
        return 0, 0
    actual_start = record.approved_clock_in or record.first_clock_in or record.program_clock_in
    actual_end = record.approved_clock_out or record.last_clock_out or record.program_clock_out
    late = early = 0
    if record.scheduled_start_at is not None and actual_start is not None:
        late = max(0, int((actual_start - record.scheduled_start_at).total_seconds() // 60))
    if record.scheduled_end_at is not None and actual_end is not None:
        early = max(0, int((record.scheduled_end_at - actual_end).total_seconds() // 60))
    return late, early


def _attendance_lateness(
    records: list[AttendanceDailyRecord],
    salary_basis: Decimal,
    daily_hours: Decimal,
    permissions: dict | None = None,
    waivers: tuple[set, bool] | None = None,
    cancel_at: int | None = None,
    tolerated_limit: int | None = None,
) -> tuple[int, int, Decimal]:
    """Month lateness from approved daily records, under the monthly rules in app/lateness_rules.py.

    permissions maps (work_date, kind) to "P15" or "P120" for HR-assigned permissions (table lateness_permissions).
    cancel_at and tolerated_limit are the month's figures from lateness_rules.month_lateness_limits (9 and 6
    in a full month, scaled down together for a partly worked month).
    Minutes are whole minutes (seconds dropped). Money is summed exactly and rounded once.
    """
    from app.lateness_rules import (CANCEL_AT, EARLY, LATE, TOLERATED_PER_MONTH, LatenessEvent,
                                    evaluate_month)

    permissions = permissions or {}
    waived_days, waived_month = waivers or (set(), False)
    late_total = 0
    early_total = 0
    events = []
    for record in records:
        if record.status != "approved":
            continue
        # A waived day is forgiven completely (leave-attendance rules:85 — an exempted day does not count toward the counter, 1 Dec 2026 01:24:09): it costs nothing, counts
        # toward neither the
        # cancel counter nor the warning, and does not use a tolerated slot. The earlier "money only" answer
        # is superseded; app.lateness_rules.evaluate_month does the forgiving.
        waived = waived_month or record.work_date in waived_days
        late, early = record_late_early_minutes(record)
        late_total += late
        early_total += early
        day = record.work_date
        if late:
            events.append(LatenessEvent(day, LATE, late, permissions.get((day, LATE)), waived))
        if early:
            events.append(LatenessEvent(day, EARLY, early, permissions.get((day, EARLY)), waived))
    result = evaluate_month(events, salary_basis, daily_hours, cancel_at or CANCEL_AT,
                            tolerated_limit or TOLERATED_PER_MONTH)
    return late_total, early_total, result.deduction, result.deducted_by_day


@dataclass(frozen=True)
class MonthDeductions:
    """What payroll takes off one employee's month for absence and lateness, before any other line."""
    absence_days: Decimal
    absence_deduction: Decimal
    late_minutes: int
    early_minutes: int
    lateness_deduction: Decimal


def employee_month_deductions(db: Session, employee_id: int, *, salary_basis: Decimal, daily_hours: Decimal,
                              periods: list, year: int, month: int) -> MonthDeductions:
    """The absence and lateness deductions for one employee-month, through the very functions the payroll run uses.

    Used where a figure must match what payroll will pay without a payroll run existing yet (the clearance of a
    leaver). It reads the same sources as create_payroll_run: approved daily records, lateness permissions and
    waivers, the Excel-only flag, month_lateness_limits for the days employed, absence_days_for_period and
    absence_deduction. It writes nothing. A change to how payroll takes absence or lateness off must be made in
    those functions, so both readers move together; tests/test_clearance_matches_payroll.py pins the equality.
    """
    from app.attendance_excel_only import flagged_ids

    start, end, _pay_date = payroll_period(year, month)
    days_in_month = monthrange(year, month)[1]
    payable_days = _active_days(periods, start, end)
    charged_days: dict = {}
    if employee_id in flagged_ids(db, start):  # the flag in force in that month (ATT-1)
        late_minutes, early_minutes, late_deduction = 0, 0, Decimal("0.00")
    else:
        records = db.scalars(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.employee_id == employee_id,
            AttendanceDailyRecord.work_date >= start,
            AttendanceDailyRecord.work_date <= end,
            AttendanceDailyRecord.status == "approved",
        )).all()
        cancel_at, tolerated_limit = month_lateness_limits(payable_days, days_in_month)
        late_minutes, early_minutes, late_deduction, charged_days = _attendance_lateness(
            records, salary_basis, daily_hours,
            load_lateness_permissions_bulk(db, [employee_id], start, end).get(employee_id, {}),
            load_lateness_waivers_bulk(db, [employee_id], start, end).get(employee_id, (set(), False)),
            cancel_at, tolerated_limit,
        )
    from app.absence_weight_service import absence_day_weights
    from app.payroll_math import absence_deduction_for_days, lateness_deduction_for_days

    weights = absence_day_weights(db, employee_id, start, end)
    changes = _month_basic_changes(db, employee_id, start, end)
    days = Decimal(sum(weights.values())) if weights else absence_days_for_period(db, employee_id, start, end)
    # The same per-day pricing the run charges: a salary that changes inside the month prices each day where it
    # falls, so the leaver's sheet and the payroll item cannot disagree.
    if weights:
        priced_days = {day: _rate_on_day(salary_basis, changes, day) * Decimal(weight)
                       for day, weight in weights.items()}
        absence = absence_deduction_for_days(priced_days, days_in_month)
    else:
        absence = absence_deduction(salary_basis, year, month, days)
    if late_deduction and charged_days:
        priced = {(day, "early" if kind == "early" else "late"): (_rate_on_day(salary_basis, changes, day), minutes)
                  for (day, kind), minutes in charged_days.items()}
        late_deduction = lateness_deduction_for_days(priced, daily_hours)
    return MonthDeductions(days, absence, late_minutes, early_minutes, late_deduction)


class AbsenceLeaveConflictError(ValueError):
    """Approval blocked: unreviewed absence/paid-leave conflicts."""

    def __init__(self, employee_codes: list[str]):
        super().__init__("Unreviewed absence/paid-leave conflicts: " + ", ".join(employee_codes))
        self.employee_codes = employee_codes


def absence_leave_conflicts(db: Session, item: PayrollItem, run: PayrollRun) -> list[LeaveRecord]:
    """Confirmed paid leave overlapping the run period while absence days are entered.

    Absence days are a manual month-level entry; a confirmed paid leave record in
    the same period means the deduction may double-charge the employee. This is a
    review trigger, never an automatic verdict: HR reviews and either corrects the
    absence days or explicitly confirms the deduction stands.
    """
    if Decimal(item.absence_days) <= 0:
        return []
    return db.scalars(
        select(LeaveRecord)
        .join(LeaveType, LeaveType.id == LeaveRecord.leave_type_id)
        .where(
            LeaveRecord.employee_id == item.employee_id,
            LeaveRecord.status == "confirmed",
            LeaveType.is_paid.is_(True),
            LeaveRecord.start_date <= run.period_end,
            LeaveRecord.end_date >= run.period_start,
        )
        .order_by(LeaveRecord.start_date)
    ).all()


def _register_digest(db: Session, item: PayrollItem, run: PayrollRun) -> str:
    """Exact day-register facts for the item's month, bound into the review.

    Display/invalidations only: no mapping of register codes to absence days.
    """
    import hashlib
    from app.models import LeaveRegisterEntry
    rows = db.scalars(
        select(LeaveRegisterEntry).where(
            LeaveRegisterEntry.employee_id == item.employee_id,
            LeaveRegisterEntry.work_date >= run.period_start,
            LeaveRegisterEntry.work_date <= run.period_end,
        ).order_by(LeaveRegisterEntry.work_date)
    ).all()
    raw = ";".join(f"{r.id}:{r.work_date}:{r.code}:{r.revision}" for r in rows)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _absence_leave_fingerprint(
    item: PayrollItem, run: PayrollRun, conflicts: list[LeaveRecord], db: Session | None = None
) -> str:
    """Bind a review confirmation to the exact inputs it covered.

    Any later change to the conflicting leave set (added, cancelled, edited) or
    to the absence days invalidates the fingerprint, so approval requires a
    fresh human review instead of silently reusing a stale confirmation. When a
    session is supplied, the month's day-register facts are bound too, so a
    register edit after review also requires a fresh review.
    """
    import hashlib
    leave_parts = ",".join(
        f"{leave.id}:{leave.start_date}:{leave.end_date}" for leave in conflicts
    )
    raw = f"{item.employee_id}|{run.period_start}|{Decimal(item.absence_days)}|{leave_parts}"
    if db is not None:
        raw += f"|reg:{_register_digest(db, item, run)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def review_absence_leave_conflict(db: Session, item: PayrollItem, actor: str) -> None:
    run = db.get(PayrollRun, item.payroll_run_id)
    if run is None or run.status not in {"draft", "reopened"}:
        raise ValueError("Conflict review is possible only while payroll is draft or reopened.")
    conflicts = absence_leave_conflicts(db, item, run)
    if not conflicts:
        raise ValueError("لا يوجد تعارض غياب مع إجازة مدفوعة قائم لهذا البند.")
    item.absence_leave_reviewed = True
    item.absence_leave_review_fingerprint = _absence_leave_fingerprint(item, run, conflicts, db)
    _audit(
        db, actor=actor, action="absence_leave_conflict_reviewed",
        entity_type="payroll_item", entity_id=str(item.id),
        old_value="false", new_value="true",
        reason="HR reviewed absence deduction against confirmed paid leave.",
    )


def _leaver_ids_in_run(db: Session, run: PayrollRun, employee_ids) -> set[int]:
    """Employees whose service ends inside the run month and who have no later or open service period (their last month)."""
    ids = set(employee_ids)
    if not ids:
        return set()
    ended = set(db.scalars(select(EmployeeServicePeriod.employee_id).where(
        EmployeeServicePeriod.employee_id.in_(ids),
        EmployeeServicePeriod.end_date >= run.period_start,
        EmployeeServicePeriod.end_date <= run.period_end,
    )).all())
    continuing = set(db.scalars(select(EmployeeServicePeriod.employee_id).where(
        EmployeeServicePeriod.employee_id.in_(ended or {-1}),
        or_(EmployeeServicePeriod.end_date.is_(None), EmployeeServicePeriod.end_date > run.period_end),
    )).all())
    return ended - continuing


def _leaver_later_installments(db: Session, run: PayrollRun, employee_ids, lock: bool = False):
    """Item 4 (Mo, 29 Nov 12:35:02, quoted reply): at the end of service ALL unpaid installment parts of later months are
    taken in the last month, outside the 25% cap. Returns (installment, advance) pairs."""
    leavers = _leaver_ids_in_run(db, run, employee_ids)
    if not leavers:
        return []
    q = (select(AdvanceInstallment, AdvanceRequest)
         .join(AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id)
         .where(AdvanceInstallment.payroll_month > run.period_start,
                AdvanceInstallment.status == "scheduled",
                AdvanceInstallment.applied_payroll_run_id.is_(None),
                AdvanceRequest.status == "paid",
                AdvanceRequest.employee_id.in_(leavers)))
    if lock:
        q = q.with_for_update()
    return list(db.execute(q).all())


# The deduction lines HR may approve or cancel by hand (leave-attendance rules:90 — approve or cancel every deduction, 4 Dec 2026 01:17:14, mockup 1).
# Insurance share and taxes
# are not here: the law computes them, and cancelling one would produce a payroll that is simply wrong. The
# advance deduction is not here either: waiving an installment belongs in the debt module, where the balance
# lives, not in a payroll line that would silently leave the debt outstanding.
DEDUCTION_LINES = {
    "lateness": "lateness_deduction",
    "absence": "absence_deduction",
    "other": "other_deductions",
    "sanction": "staff_sanction_amount",
}


def deduction_decisions(item: PayrollItem) -> dict:
    """The item's recorded per-line decisions, as a plain dict. Never guesses: unreadable evidence raises."""
    raw = getattr(item, "deduction_decisions", None)
    if not raw:
        return {}
    try:
        saved = json.loads(raw)
    except ValueError as exc:
        raise ValueError("Recorded deduction decision evidence is unreadable.") from exc
    if not isinstance(saved, dict) or any(key not in DEDUCTION_LINES or not isinstance(value, dict)
                                          or value.get("status") not in {"approved", "cancelled"}
                                          for key, value in saved.items()):
        raise ValueError("Recorded deduction decision evidence is unreadable.")
    return saved


# Every deduction line a payslip, register, report or total prints, in print order: (line key, item column).
# One list, so no screen or total can leave out a line the net still counts.
DEDUCTION_LINE_COLUMNS = (
    ("absence", "absence_deduction"),
    ("lateness", "lateness_deduction"),
    ("insurance", "insurance_share"),
    ("taxes", "taxes"),
    ("other", "other_deductions"),
    ("advance", "advance_deduction"),
    ("sanction", "staff_sanction_amount"),
    ("carried", "carried_in_deduction"),
)


def cancelled_deduction_columns(item: PayrollItem) -> set:
    """The item columns whose line HR cancelled."""
    return {DEDUCTION_LINES[kind] for kind, decision in deduction_decisions(item).items()
            if decision["status"] == "cancelled"}


def deduction_line_amounts(item: PayrollItem) -> dict:
    """The money each deduction line actually takes out of the pay, keyed by the item column.

    A line HR cancelled reads zero. Its stored amount stays on the item for the record, so a payslip can
    print the line at zero and still have gross minus the listed lines equal the net.
    """
    decisions = deduction_decisions(item)
    amounts = {}
    for kind, column in DEDUCTION_LINE_COLUMNS:
        amount = Decimal(getattr(item, column) or 0)
        amounts[column] = (Decimal("0.00") if decisions.get(kind, {}).get("status") == "cancelled"
                           else amount)
    return amounts


def deduction_line_amount(item: PayrollItem, column: str) -> Decimal:
    """One deduction line's effective amount, by the item column that stores it (see deduction_line_amounts)."""
    return deduction_line_amounts(item)[column]


def cancelled_deduction_total(item: PayrollItem) -> Decimal:
    """Money the cancelled lines remove from the total: their own amount, never a recomputation."""
    stored = {column: Decimal(getattr(item, column) or 0) for _, column in DEDUCTION_LINE_COLUMNS}
    return sum((stored[column] for column in cancelled_deduction_columns(item)), Decimal("0.00"))


def _record_decision_amounts(db: Session, item: PayrollItem, actor: str) -> None:
    """Keep each recorded decision's amount true to the live line, and audit a move instead of hiding it.

    A figure can move after the decision - a lateness rule re-run, an absence day added - and the record of what
    HR cancelled (or approved) has to keep saying which amount that was. So the stored amount follows the live
    column, and a move writes its own audit row: "cancelled amount changed from X to Y". A cancelled line still
    reads zero in every total, whatever the amount now is.
    """
    decisions = deduction_decisions(item)
    if not decisions:
        return
    before = json.dumps(decisions, sort_keys=True, separators=(",", ":"))
    moved = []
    for kind, decision in decisions.items():
        live = Decimal(getattr(item, DEDUCTION_LINES[kind]) or 0)
        stored = Decimal(str(decision.get("amount", live)))
        if stored == live:
            continue
        decision["amount"] = str(live)
        moved.append((decision["status"], stored, live))
    if not moved:
        return
    item.deduction_decisions = json.dumps(decisions, sort_keys=True, separators=(",", ":"))
    for status, stored, live in moved:
        _audit(db, actor=actor, action="payroll_deduction_amount_changed",
               entity_type="payroll_item", entity_id=str(item.id), old_value=before,
               new_value=item.deduction_decisions,
               reason=f"{status} amount changed from {stored} to {live}")


def overtime_divisor_hours(item: PayrollItem) -> Decimal:
    """The overtime divisor (leave-attendance rules:70 — «كله علي 8 عدا الصيانه علي 9 ثابت كله», 5 Dec 2026 09:35): 8 hours for everyone, 9 for the departments
    HR names.

    The daily review screen reads the same rule, so the number shown there and the number this month's
    arithmetic uses cannot differ. The item keeps the divisor it was created with, taken from the department on
    the 1st, so a transfer mid-month never re-prices an earlier month by today's department; an item created
    before the column existed falls back to the live department. A detached object (a simulation copy) carries
    its stored divisor with it and keeps the rule's default of 8 only when it has none."""
    from sqlalchemy.orm import object_session
    from app.overtime_divisor import DIVISOR, rate_divisor_for_item
    stored = getattr(item, "overtime_divisor_hours", None)
    if stored is not None:
        return Decimal(int(stored))
    session = object_session(item) if hasattr(item, "_sa_instance_state") else None
    if session is None:
        return Decimal(DIVISOR)
    return Decimal(rate_divisor_for_item(session, item))


# Every money column on a payroll item is Numeric(12,2): ten digits before the point. An allowance entry accepts ten
# digits on its own, and the sum of several lines plus the basic can pass the ceiling, where it used to reach the insert
# and come back as a database failure the clerk could do nothing with (LIM-1).
MONEY_COLUMN_CEILING = Decimal("9999999999.99")


class PayrollAmountCeilingError(ValueError):
    """A computed money figure is larger than any money column can hold, so the month is refused before it is written.

    The code is what the allowance page reports; the message is for the log and carries the field and the figure.
    """

    code = "allowance_ceiling"

    def __init__(self, field, amount):
        self.field = field
        self.amount = amount
        super().__init__(f"{field} is {amount}, above the largest amount a money column holds ({MONEY_COLUMN_CEILING}).")


def _rewrite_absence_day_rates(db, item, start, end, basic_changes=None, weights=None) -> None:
    """Replace this item's absence rows with the weights in force now, at the rate in force on each day."""
    from app.models import PayrollItemDayRate

    db.execute(delete(PayrollItemDayRate).where(
        PayrollItemDayRate.payroll_item_id == item.id, PayrollItemDayRate.kind == "absence"))
    if basic_changes is None:
        basic_changes = _month_basic_changes(db, item.employee_id, start, end)
    _write_absence_day_rates(db, item, Decimal(item.salary_basis), basic_changes, start, end, weights)


def _month_basic_changes(db, employee_id, start, end) -> list:
    """The basic-salary changes that took effect inside the month, in order."""
    from app.models import EmployeeChange

    return db.scalars(select(EmployeeChange).where(
        EmployeeChange.employee_id == employee_id,
        EmployeeChange.field_name == "basic_salary",
        EmployeeChange.effective_date > start,
        EmployeeChange.effective_date <= end,
    ).order_by(EmployeeChange.effective_date, EmployeeChange.id)).all()


def _rewrite_lateness_day_rates(db, item, snapshot_basic, basic_changes, charged_days, daily_hours) -> Decimal:
    """Replace this item's lateness and early rows with the days just charged, and price the month from them."""
    from app.models import PayrollItemDayRate
    from app.payroll_math import lateness_deduction_for_days

    db.execute(delete(PayrollItemDayRate).where(
        PayrollItemDayRate.payroll_item_id == item.id,
        PayrollItemDayRate.kind.in_(("lateness", "early_leave")),
    ))
    ordered = sorted(basic_changes or [], key=lambda c: (c.effective_date, c.id))
    priced = {}
    for (day, kind), minutes in charged_days.items():
        rate = snapshot_basic
        for change in ordered:
            if change.effective_date <= day:
                rate = _coerce_employee_history_value("basic_salary", change.new_value)
        stored_kind = "early_leave" if kind == "early" else "lateness"
        db.add(PayrollItemDayRate(payroll_item_id=item.id, work_date=day, kind=stored_kind,
                                  rate=rate, quantity=Decimal(minutes)))
        priced[(day, kind)] = (rate, minutes)
    db.flush()
    return lateness_deduction_for_days(priced, daily_hours) if priced else Decimal("0.00")


def _write_lateness_day_rates(db, item, snapshot_basic, basic_changes, charged_days, daily_hours) -> Decimal:
    """Store the minutes charged on each day with the rate in force then, and price the month from those rows."""
    from app.models import PayrollItemDayRate
    from app.payroll_math import lateness_deduction_for_days

    ordered = sorted(basic_changes or [], key=lambda c: (c.effective_date, c.id))
    priced = {}
    for (day, kind), minutes in charged_days.items():
        rate = snapshot_basic
        for change in ordered:
            if change.effective_date <= day:
                rate = _coerce_employee_history_value("basic_salary", change.new_value)
        stored_kind = "early_leave" if kind == "early" else "lateness"
        db.add(PayrollItemDayRate(payroll_item_id=item.id, work_date=day, kind=stored_kind,
                                  rate=rate, quantity=Decimal(minutes)))
        priced[(day, kind)] = (rate, minutes)
    db.flush()
    return lateness_deduction_for_days(priced, daily_hours)


def _rate_on_day(snapshot_basic: Decimal, basic_changes, day) -> Decimal:
    """The basic salary in force on one day: the snapshot, moved by every change effective on or before it."""
    rate = snapshot_basic
    for change in sorted(basic_changes or [], key=lambda c: (c.effective_date, c.id)):
        if change.effective_date <= day:
            rate = _coerce_employee_history_value("basic_salary", change.new_value)
    return rate


def _write_absence_day_rates(db, item, snapshot_basic, basic_changes, start, end, weights=None) -> None:
    """Store the rate in force on each absent day, so the figure can be reproduced after a later raise.

    ``weights`` is the employee's day weights when the caller has already read them for a whole run, so a close
    does not query once per employee.
    """
    from app.absence_weight_service import absence_day_weights
    from app.models import PayrollItemDayRate

    if weights is None:
        weights = absence_day_weights(db, item.employee_id, start, end)
    if not weights:
        return
    ordered = sorted(basic_changes or [], key=lambda c: (c.effective_date, c.id))
    for day, weight in weights.items():
        rate = snapshot_basic
        for change in ordered:
            if change.effective_date <= day:
                rate = _coerce_employee_history_value("basic_salary", change.new_value)
        db.add(PayrollItemDayRate(payroll_item_id=item.id, work_date=day, kind="absence",
                                  rate=rate, quantity=Decimal(weight)))
    db.flush()


def _stored_day_rates(item):
    """The rates payroll already charged this item's days at, keyed by kind and date.

    An item that is not a mapped row - a plain object a test builds, or one never added to a session - has no stored
    rates. Asking the session about it raises `UnmappedInstanceError` instead of answering, so the question is only put
    when there is an instance to put it to; the single-rate figure is what such an item holds.
    """
    from sqlalchemy.orm import object_session

    from app.models import PayrollItemDayRate

    db = object_session(item) if hasattr(item, "_sa_instance_state") else None
    if db is None or item.id is None:
        return {}
    rows = db.scalars(select(PayrollItemDayRate).where(PayrollItemDayRate.payroll_item_id == item.id)).all()
    return {(row.kind, row.work_date): row for row in rows}


def _absence_deduction_from_stored_rates(item, run) -> Decimal:
    """Absence charged at the rate stored for each absent day.

    An item built before the day rates existed has none: it keeps the single-rate figure it was printed with, so a
    closed month is never re-priced. An item that has absence days but no stored rates and is no longer open is
    refused instead of being recomputed into a figure nobody can defend.
    """
    rows = {key: row for key, row in _stored_day_rates(item).items() if key[0] == "absence"}
    days = Decimal(item.absence_days)
    # Bounds first, and before anything is priced. A figure that cannot exist in the month is the reason HR can act
    # on, and it is true whatever state the month is in. The stored-rate refusal below is the narrower case (a month
    # that was already printed and carries no day rates) and it used to answer first, so the simulation reported
    # "engine" for days that simply do not fit the month (10 Dec 2026).
    days_in_month = absence_days_in_month(days, run.period_start.year, run.period_start.month)
    manual = bool(getattr(item, "absence_days_manual", False))
    if rows and not manual:
        priced = {day: row.rate * row.quantity for (_, day), row in rows.items()}
        return absence_deduction_for_days(priced, days_in_month)
    # Days HR typed as a number carry no dates, so there is nothing to price day by day: the single rate is the only
    # figure the record supports, and it is not a re-pricing.
    if days > 0 and not manual and getattr(run, "status", "draft") not in ("draft", "open"):
        raise ValueError(
            f"Payroll item {item.id} carries {days} absence day(s) with no stored day rates and its "
            "run is no longer open; the figure cannot be recomputed without re-pricing a month that was printed."
        )
    return absence_deduction(
        Decimal(item.salary_basis), run.period_start.year, run.period_start.month, days
    )


def _lateness_deduction_from_stored_rates(item, run):
    """Lateness and early departure charged at the rate stored for each charged day.

    Returns None when this item has no stored rows, so the caller keeps the figure the item already carries: a month
    built before the day rates existed is never re-priced. An item that carries a lateness figure but has no rows to
    reproduce it and is no longer open is refused instead of being recomputed into a figure nobody can defend
    (a closed month must print the same number it printed).
    """
    from app.payroll_math import lateness_deduction_for_days

    rows = {key: row for key, row in _stored_day_rates(item).items()
            if key[0] in ("lateness", "early_leave")}
    if rows:
        priced = {(day, "early" if kind == "early_leave" else "late"): (Decimal(str(row.rate)),
                                                                        int(Decimal(str(row.quantity))))
                  for (kind, day), row in rows.items()}
        return lateness_deduction_for_days(priced, Decimal(item.daily_hours))
    if Decimal(item.lateness_deduction or 0) > 0 and getattr(run, "status", "draft") not in ("draft", "open"):
        raise ValueError(
            f"Payroll item {item.id} carries a lateness deduction of {item.lateness_deduction} with no stored day "
            "rates and its run is no longer open; the figure cannot be recomputed without re-pricing a month that "
            "was printed."
        )
    return None


def recompute_payroll_item(item: PayrollItem, run: PayrollRun) -> None:
    overtime_rate = overtime_hourly_rate(
        Decimal(item.salary_basis), overtime_divisor_hours(item)
    )
    if item.overtime_daily_digest is None:
        # Multiply first, round once (ORDER-1): the rounded hourly rate times the hours lost a piastre at an exact
        # half-piastre. overtime_rate stays for the callers that show a rate.
        item.overtime_amount = (
            overtime_amount(Decimal(item.salary_basis), Decimal(item.overtime_hours),
                            overtime_divisor_hours(item))
            if item.overtime_approved else Decimal('0.00')
        )
    # Daily-ledger amount already carries its explicit monthly rounding contract.
    # This pure calculator must not overwrite it using a single monthly divisor.
    item.absence_deduction = _absence_deduction_from_stored_rates(item, run)
    # Lateness is priced from the rows the month was charged on too, so a salary edited after the close cannot move
    # a figure that was already printed. A figure HR typed is their own number by design: the
    # rows behind the rules no longer describe it, so it is never re-derived from them.
    if not getattr(item, "lateness_manual", False):
        stored_lateness = _lateness_deduction_from_stored_rates(item, run)
        if stored_lateness is not None:
            item.lateness_deduction = stored_lateness
    from app.allowance_catalog import total as allowance_total
    gross = (
        allowance_total(item) +
        Decimal(item.base_salary)
        + Decimal(item.attendance_bonus)
        + Decimal(item.performance_bonus)
        + Decimal(item.occupancy_bonus)
        + Decimal(item.overtime_amount)
        + Decimal(item.other_bonus)
        + Decimal(item.staff_reward_amount)
        # Leave cash is not salary, but it is pay: it keeps its own line and it is added to the net in the month it is
        # approved (rules item 1, Mo's explicit approval 28 Nov 2026 16:32, wamid ...MEI0NTI0MzcA). Leaving it out of the
        # gross printed a figure under the net that payment_totals() then refused to pay, so the allowance had no way out
        # of the program at all (10 Dec 2026).
        + Decimal(item.leave_cash_amount or 0)
    )
    # A cancelled line keeps its amount on the item and leaves the total: the same helper every payslip,
    # register and report total reads, so no summation can disagree with the net.
    deductions = sum(deduction_line_amounts(item).values(), Decimal("0.00"))
    net = money(gross - deductions)
    if net < 0:
        # Net pay never goes below zero; the excess is carried to the employee's next month as a separate
        # deduction line (a design note, not an approval record).
        # Leave cash must never be added back here to shrink this excess. The cash-out receipts are recorded, not paid:
        # nothing has left the hotel's account for them, so they cannot settle a debt the month could not deduct. Doing
        # that would write off a real debt with money nobody received. The cash-out cases therefore carry the excess
        # forward; the figure is what the arithmetic gives, not a defect to be repaired.
        item.carried_out_amount = -net
        net = Decimal("0.00")
    else:
        item.carried_out_amount = Decimal("0.00")
    # The net is stored in whole pounds, so the printed net, the stored net and the amount paid are one figure
    # (8 Dec 2026 decisions item 12 (PROJECT_DECISIONS_NOTEBOOK_AR.md:2025): the net is rounded to a whole pound and stored that way). What the payslip's printed lines cannot reach prints on its own
    # «فرق التقريب» line instead of living in a half pound nobody was paid.
    item.net_pay = printed_pounds(net)
    # No figure above the column ceiling is written: the insert would fail with a database error the clerk cannot act
    # on. Each field is checked by name so the page can say which one is too large (LIM-1).
    for field in ("base_salary", "attendance_bonus", "performance_bonus", "occupancy_bonus", "overtime_amount",
                  "other_bonus", "staff_reward_amount", "absence_deduction", "carried_out_amount", "net_pay"):
        value = getattr(item, field, None)
        if value is not None and Decimal(value) > MONEY_COLUMN_CEILING:
            raise PayrollAmountCeilingError(field, value)


def _carry_in_for(db: Session, employee_id: int, start: date) -> Decimal:
    """Excess deductions the same employee's most recent earlier item could not absorb (net held at zero).

    The rule lives in app.payroll_carry_in: an excess a recorded debt already covers is not a carry (review D10), and a
    carry that was released never applies again (10 Dec 2026).
    """
    from app.payroll_carry_in import source_of
    return source_of(db, employee_id, start)[1]


def _later_item(db: Session, item: PayrollItem, run: PayrollRun):
    return db.scalar(
        select(PayrollItem)
        .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
        .where(PayrollItem.employee_id == item.employee_id, PayrollRun.period_start > run.period_start)
        .order_by(PayrollRun.period_start)
        .limit(1)
    )


def _staff_action_target(action, rewards: dict, sanctions: dict) -> dict:
    """The line a financial entry is priced on.

    The table allows a reward and a sanction only, so any other kind is a row nobody classified. It used to fall to the
    sanction line by default, which took money off a pay for an entry that was never decided to be a deduction
    (10 Dec 2026, Muse defect 2 on :981). An unknown kind now stops the month by name.
    """
    if action.kind == "reward":
        return rewards
    if action.kind == "sanction":
        return sanctions
    raise ValueError(
        f"بند مالي بنوع غير معروف ({action.kind}). راجع نوع البند قبل إنشاء المسير."
    )


def _open_threeway_review_items(db, start: date, end: date) -> int:
    """Unresolved three-source review items for the period (U10's store owns the definition).

    Imported here rather than at module level so this gate can be tested on its own.
    """
    from app.threeway_review_store import open_item_count

    return open_item_count(db, start, end)


def create_payroll_run(db: Session, *, year: int, month: int, actor: str,
                       threeway_acknowledged: bool = False, language: str = "ar") -> PayrollRun:
    # `language` reaches the refusal sentences: they print a name, and the raw `full_name` put Arabic inside the
    # English and Chinese sentences (reviewer 3, 10 Dec 2026).
    start, end, pay_date = payroll_period(year, month)
    attendance_month = db.scalar(
        select(AttendanceMonth).where(
            AttendanceMonth.period_start == start,
            AttendanceMonth.period_end == end,
        )
    )
    # Attendance for the month must be approved (shift schedules and three-source review:15 — monthly approval needs
    # the department file, 4 Dec 2026 21:52), the fingerprint batch (the primary source) linked, and every three-source review item for the month resolved.
    if (
        attendance_month is None
        or attendance_month.status != "approved"
        or attendance_month.fingerprint_import_batch_id is None
    ):
        raise PayrollCreateError("create_unapproved",
                                 "Attendance for this exact month must be fully approved before payroll.")
    # The 2026 retroactive load carries no three-source review, so blocking on
    # open review items would lock every 2026 month. Open items warn and ask for an explicit acknowledgement instead
    # of refusing the run (shift schedules and three-source review:16 — a month with no review at all warns and asks
    # for acknowledgment, 5 Dec 2026 09:37).
    open_review_items = _open_threeway_review_items(db, start, end)
    if open_review_items > 0 and not threeway_acknowledged:
        raise PayrollCreateError("create_threeway",
                                 "Open three-way review items for this month must be acknowledged before payroll.")
    existing = db.scalar(
        select(PayrollRun.id).where(PayrollRun.period_start == start, PayrollRun.status != "cancelled")
    )
    if existing is not None:
        raise PayrollCreateError("create_exists", "A payroll run already exists for this month.")
    # A later month cannot be
    # created while an earlier month's run is still open (draft, approved or reopened).
    earlier_open = db.scalar(
        select(PayrollRun.id).where(
            PayrollRun.period_start < start, PayrollRun.status.notin_(("closed", "cancelled"))
        ).limit(1)
    )
    if earlier_open is not None:
        raise PayrollCreateError("create_earlier_open",
                                 "An earlier payroll run is still open; close it before creating a later month.")

    service_periods = db.scalars(
        select(EmployeeServicePeriod).where(
            EmployeeServicePeriod.start_date <= end,
            or_(EmployeeServicePeriod.end_date.is_(None), EmployeeServicePeriod.end_date >= start),
        ).order_by(EmployeeServicePeriod.employee_id, EmployeeServicePeriod.start_date)
    ).all()
    periods_by_employee: dict[int, list[EmployeeServicePeriod]] = {}
    for period in service_periods:
        periods_by_employee.setdefault(period.employee_id, []).append(period)

    if not periods_by_employee:
        # Refused before the run row is created, so nothing is written at all (10 Dec 2026).
        raise NoEmployeeInServiceError(
            'No employee is in service in %04d-%02d, so there is no payroll run to create.' % (year, month)
        )

    run = PayrollRun(
        overtime_daily_required=True,
        period_start=start,
        period_end=end,
        pay_date=pay_date,
        status="draft",
        created_by=actor,
    )
    db.add(run)
    db.flush()

    installments = db.execute(
        select(AdvanceInstallment, AdvanceRequest)
        .join(AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id)
        .where(
            AdvanceInstallment.payroll_month == start,
            AdvanceInstallment.status == "scheduled",
            AdvanceInstallment.applied_payroll_run_id.is_(None),
            AdvanceRequest.status == "paid",
        )
        .with_for_update()
    ).all()
    advances_by_employee: dict[int, Decimal] = {}
    for installment, advance in installments:
        advances_by_employee[advance.employee_id] = (
            advances_by_employee.get(advance.employee_id, Decimal("0.00")) + Decimal(installment.amount)
        )
    for installment, advance in _leaver_later_installments(db, run, set(periods_by_employee)):
        advances_by_employee[advance.employee_id] = (
            advances_by_employee.get(advance.employee_id, Decimal("0.00")) + Decimal(installment.amount)
        )

    staff_actions = db.scalars(
        select(StaffAction).where(
            StaffAction.payroll_month == start,
            StaffAction.status == "approved",
            StaffAction.is_financial.is_(True),
            StaffAction.payroll_run_id.is_(None),
            StaffAction.payroll_applied_at.is_(None),
        )
    ).all()
    rewards_by_employee: dict[int, Decimal] = {}
    sanctions_by_employee: dict[int, Decimal] = {}
    for action in staff_actions:
        target = _staff_action_target(action, rewards_by_employee, sanctions_by_employee)
        target[action.employee_id] = target.get(action.employee_id, Decimal("0.00")) + Decimal(action.amount)

    days_in_month = monthrange(year, month)[1]
    from app.attendance_excel_only import flagged_ids
    excel_only_ids = flagged_ids(db, start)  # the flag in force in this month, not today's (ATT-1)
    included_employee_ids = set()
    # One prefetch per source table instead of one query per employee: the close used to
    # load the employee, their change history, their attendance days, their lateness
    # permissions and waivers, and their department row by row. Same rows, same filters,
    # same order, same results; only the number of round trips changes.
    run_employee_ids = list(periods_by_employee)
    employees_by_id = {
        employee.id: employee
        for employee in db.scalars(select(Employee).where(Employee.id.in_(run_employee_ids)))
    }
    # The overtime divisor reads a saved department setting; handing the departments over once keeps the
    # statement count flat instead of asking again for every employee the run prices.
    from app.overtime_divisor import prime_cache as _prime_divisor_cache

    _prime_divisor_cache(
        db, {employee.id: employee.department_id for employee in employees_by_id.values()}
    )
    # The divisor this close prices with comes from the department on the 1st (employee_snapshot below), never
    # from the live row, so a transfer mid-month cannot re-price the whole month. The 9-hour list is read once.
    from app.overtime_divisor import DIVISOR as _DIVISOR, MAINTENANCE_DIVISOR as _MAINTENANCE_DIVISOR
    from app.overtime_divisor import nine_hour_department_ids as _nine_hour_department_ids

    nine_hour_ids = set(_nine_hour_department_ids(db))
    changes_by_employee: dict[int, list[EmployeeChange]] = {}
    attendance_by_employee: dict[int, list[AttendanceDailyRecord]] = {}
    if run_employee_ids:
        for change in db.scalars(
            select(EmployeeChange)
            .where(EmployeeChange.employee_id.in_(run_employee_ids))
            .order_by(EmployeeChange.effective_date.desc(), EmployeeChange.id.desc())
        ):
            changes_by_employee.setdefault(change.employee_id, []).append(change)
        for record in db.scalars(
            select(AttendanceDailyRecord).where(
                AttendanceDailyRecord.employee_id.in_(run_employee_ids),
                AttendanceDailyRecord.work_date >= start,
                AttendanceDailyRecord.work_date <= end,
                AttendanceDailyRecord.status == "approved",
            )
        ):
            attendance_by_employee.setdefault(record.employee_id, []).append(record)
    from app.absence_weight_service import absence_day_weights_bulk as _absence_weights_bulk
    absence_weights_by_employee = _absence_weights_bulk(db, run_employee_ids, start, end)
    lateness_permissions_by_employee = load_lateness_permissions_bulk(db, run_employee_ids, start, end)
    lateness_waivers_by_employee = load_lateness_waivers_bulk(db, run_employee_ids, start, end)
    department_ids = {e.department_id for e in employees_by_id.values() if e.department_id is not None}
    for employee_changes in changes_by_employee.values():
        for change in employee_changes:
            if change.field_name != "department_id":
                continue
            for raw in (change.old_value, change.new_value):
                try:
                    department_ids.add(int(raw))
                except (TypeError, ValueError):
                    continue
    departments_by_id = {
        department.id: department
        for department in db.scalars(select(Department).where(Department.id.in_(department_ids)))
    } if department_ids else {}
    for employee_id, periods in periods_by_employee.items():
        employee = employees_by_id.get(employee_id)
        if employee is None:
            continue
        employee_snapshot, employee_changes = _employee_snapshot_on_date(
            db, employee, start, changes_by_employee.get(employee_id, [])
        )
        # The department on the 1st decides this month's divisor, and the item stores it: the payslip prints this
        # department, so the arithmetic behind it must use the same one.
        snapshot_department_id = employee_snapshot["department_id"]
        divisor_hours = (
            _MAINTENANCE_DIVISOR if snapshot_department_id in nine_hour_ids else _DIVISOR
        )
        _prime_divisor_cache(db, {employee_id: snapshot_department_id})
        mid_period_changes = [
            change for change in employee_changes
            if change.field_name in {"basic_salary", "daily_hours"}
            and start < change.effective_date <= end
        ]
        mid_period_compensation_change = next(
            (change for change in mid_period_changes if change.field_name == "daily_hours"), None
        )
        if mid_period_compensation_change is not None:
            # Its own reason code: the plain ValueError matched none of the create route's patterns and the page told
            # HR the attendance was not approved or the month already existed (reviewer3 PAYROLL-2, 7 Dec 2026).
            from app.payroll_blockers import MidMonthHoursChange
            from app.localized_names import employee_name
            raise MidMonthHoursChange(
                f"Employee #{employee.id} has a {mid_period_compensation_change.field_name} "
                f"change effective on {mid_period_compensation_change.effective_date}. "
                "Payroll is blocked because mid-month daily-hours changes have no recorded "
                "HR policy; no rate was guessed.",
                employee=employee_name(employee, language),
                emp_code=employee.code,
                date=mid_period_compensation_change.effective_date.strftime("%d/%m/%Y"),
            )
        mid_period_basic_changes = [c for c in mid_period_changes if c.field_name == "basic_salary"]
        salary_basis = Decimal(employee_snapshot["basic_salary"])
        daily_hours = Decimal(employee_snapshot["daily_hours"])
        payable_days = _active_days(periods, start, end)
        if mid_period_basic_changes:
            base_salary = _prorated_base_by_calendar_days(
                salary_basis, mid_period_basic_changes, _active_day_set(periods, start, end), start, days_in_month
            )
        else:
            base_salary = money(salary_basis * Decimal(payable_days) / Decimal(days_in_month))
        attendance_records = attendance_by_employee.get(employee_id, [])
        if employee_id in excel_only_ids:
            # Excel-only attendance (Mo, 2 Dec 18:17): the fingerprint gives no lateness or early-leave deduction.
            late_minutes, early_minutes, late_deduction = 0, 0, Decimal("0.00")
            charged_days = {}
        else:
            cancel_at, tolerated_limit = month_lateness_limits(payable_days, days_in_month)
            late_minutes, early_minutes, late_deduction, charged_days = _attendance_lateness(
                attendance_records, salary_basis, daily_hours,
                lateness_permissions_by_employee.get(employee_id, {}),
                lateness_waivers_by_employee.get(employee_id, (set(), False)),
                cancel_at,
                tolerated_limit,
            )
        payroll_item = PayrollItem(
            payroll_run_id=run.id,
            employee_id=employee_id,
            employee_code_snapshot=employee.code,
            employee_name_snapshot=employee_snapshot["full_name"],
            # The Latin spelling is stored with the run: the stored one when HR typed it, otherwise the
            # spelling of the frozen name. A name changed after the run keeps its own snapshot, so the spelling follows
            # the frozen name in that case.
            employee_name_latin_snapshot=(
                latin_name(employee) if employee.full_name == employee_snapshot["full_name"]
                else (transliterate(employee_snapshot["full_name"]) or None)
            ),
            department_name_snapshot=(
                getattr(departments_by_id.get(snapshot_department_id), "name", None) or ""
            ),
            position_snapshot=employee_snapshot["position"],
            department_name_en_snapshot=getattr(
                departments_by_id.get(snapshot_department_id), "name_en", None
            ),
            department_name_zh_snapshot=getattr(
                departments_by_id.get(snapshot_department_id), "name_zh", None
            ),
            position_en_snapshot=employee.position_en if employee.position == employee_snapshot["position"] else None,
            position_zh_snapshot=employee.position_zh if employee.position == employee_snapshot["position"] else None,
            salary_basis=salary_basis,
            base_salary=base_salary,
            daily_hours=daily_hours,
            overtime_divisor_hours=divisor_hours,
            late_minutes=late_minutes,
            early_minutes=early_minutes,
            lateness_deduction=late_deduction,
            absence_days=Decimal(sum(absence_weights_by_employee.get(employee_id, {}).values())),
            advance_deduction=money(advances_by_employee.get(employee_id, Decimal("0.00"))),
            staff_reward_amount=money(rewards_by_employee.get(employee_id, Decimal("0.00"))),
            staff_sanction_amount=money(sanctions_by_employee.get(employee_id, Decimal("0.00"))),
            carried_in_deduction=_carry_in_for(db, employee_id, start),
            net_pay=Decimal("0.00"),
        )
        db.add(payroll_item)
        db.flush()
        from app.payroll_carry_in import record_carry_in
        record_carry_in(db, payroll_item, created_by=actor)
        _write_absence_day_rates(db, payroll_item, salary_basis, mid_period_basic_changes, start, end,
                                 absence_weights_by_employee.get(employee_id))
        if charged_days:
            late_deduction = _rewrite_lateness_day_rates(
                db, payroll_item, salary_basis, mid_period_basic_changes, charged_days, daily_hours
            )
        included_employee_ids.add(employee_id)
        recompute_payroll_item(payroll_item, run)

    if not included_employee_ids:
        # A run with no items is a trap. It can be created, but approval refuses it ("a payroll run without employee
        # items cannot be approved"), close needs an approved run, nothing deletes a run, and the later-month guard
        # then refuses every month after it: the hotel would need a database to get out, which its laptop forbids.
        # Refusing at the door is the fix; cancel_payroll_run below is the way out of a run already created (
        # 10 Dec 2026).
        raise NoEmployeeInServiceError(
            'No employee is in service in %04d-%02d, so there is no payroll run to create.' % (year, month)
        )

    # Reserve only the source records actually included in this run snapshot.
    # A later-paid advance or later-approved staff action must not be consumed
    # when this payroll is closed if it was absent from the payroll item.
    # Installments are not marked applied while a payroll run is still draft.
    # Finalization owns the idempotent application boundary.
    from app.overtime_divisor import forget_cache as _forget_divisor_cache

    _forget_divisor_cache(db)
    for action in staff_actions:
        if action.employee_id in included_employee_ids:
            action.payroll_run_id = run.id

    _audit(
        db, actor=actor, action="payroll_run_created", entity_type="payroll_run",
        entity_id=str(run.id), old_value=None, new_value=f"{start}|{end}|draft",
        reason="Created after approved attendance for the exact month.",
    )
    # The acknowledgement is a decision that carries the month past open review items, so the audit trail records who
    # gave it, when (AuditLog.created_at) and which month it covered.
    if open_review_items > 0:
        _audit(
            db, actor=actor, action="payroll_threeway_acknowledged", entity_type="payroll_run",
            entity_id=str(run.id), old_value=None,
            new_value=f"{start}|{end}|open_review_items={open_review_items}",
            reason="HR administrator acknowledged the open three-source review items for this month before creating "
                   "the run.",
        )
    capture_reviewed_figures(db, run)
    return run


def approve_overtime(db: Session, item: PayrollItem, actor: str) -> None:
    run = db.get(PayrollRun, item.payroll_run_id)
    if run is None or run.status not in {"draft", "reopened"}:
        raise ValueError("Overtime can be approved only while payroll is draft or reopened.")
    if run.overtime_daily_required or item.overtime_daily_digest is not None:raise ValueError('Daily overtime requires daily source review, not monthly approval.')
    hours = Decimal(item.overtime_hours or 0)
    if hours <= 0:
        raise ValueError("Positive overtime hours are required before approval.")
    item.overtime_approved = True
    item.overtime_approved_by = actor
    item.overtime_approved_at = utcnow()
    recompute_payroll_item(item, run)
    _record_decision_amounts(db, item, actor)
    _audit(
        db, actor=actor, action="overtime_approved", entity_type="payroll_item",
        entity_id=str(item.id), old_value="false", new_value="true",
        reason="HR administrator approved overtime.",
    )
    capture_reviewed_figures(db, db.get(PayrollRun, item.payroll_run_id))


def _entered_amount(value) -> Decimal:
    """A figure typed into a payroll item, or a ValueError the page can show.

    A non-numeric entry reached Decimal() directly and came back as an InvalidOperation, which is not the error the
    pages catch, so it escaped as a 500 instead of a rejection (reviewer3 M8, 9 Dec 2026).
    """
    try:
        return Decimal(str(value if value is not None and value != '' else 0))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Payroll values must be numbers.") from exc


def update_payroll_item(
    db: Session, item: PayrollItem, values: dict, actor: str, language: str = "ar"
) -> None:
    # The refusal sentences print the employee's name, so they need the page's language: the raw snapshot put an Arabic
    # name inside an English sentence («مظفر تجريبي was given 0.5 days») beside a Latin name in the row next to it
    # (reviewer 3, 10 Dec 2026). `item_employee_name` is the same helper the sheets use.
    run = db.get(PayrollRun, item.payroll_run_id)
    if run is None or run.status not in {"draft", "reopened"}:
        raise ValueError("Payroll items can be edited only while the run is draft or reopened.")
    paid_total = db.scalar(
        select(func.coalesce(func.sum(PayrollPayment.amount), 0)).where(
            PayrollPayment.payroll_item_id == item.id
        )
    )
    if Decimal(str(paid_total or 0)) > 0:
        raise ValueError("A payroll item with recorded payments cannot be edited; record an adjustment separately.")
    if (run.overtime_daily_required or item.overtime_daily_digest is not None) and 'overtime_hours' in values and _entered_amount(values['overtime_hours'])!=item.overtime_hours:raise ValueError('Daily overtime hours require an explicit day replacement.')
    old = {}
    new = {}
    for key, value in values.items():
        if key not in MANUAL_ITEM_FIELDS:
            raise ValueError(f"Field {key} cannot be edited.")
        if key == "note":
            normalized = (value or "").strip() or None
        else:
            normalized = _entered_amount(value)
            if normalized < 0:
                raise ValueError("Payroll values cannot be negative.")
            if key == "absence_days":
                # Absence is whole days only (the recorded rule is "no half-day absence"). A fraction used to be
                # accepted here and priced by the recompute, so half a day of absence was deducted.
                from app.localized_names import item_employee_name
                from app.payroll_blockers import AbsenceNotWholeDays
                if normalized != normalized.to_integral_value():
                    raise AbsenceNotWholeDays(
                        f"Absence days {normalized} are not whole days.",
                        employee=item_employee_name(item, language),
                        entered=normalized,
                    )
                # A figure the month cannot hold was stored here and refused later by the recompute, whose error the
                # page swallowed into a generic message (reviewer3 PAYROLL-4, 7 Dec 2026).
                from calendar import monthrange
                from app.payroll_blockers import AbsenceDaysOverLimit
                month_days = monthrange(run.period_start.year, run.period_start.month)[1]
                if normalized > month_days:
                    raise AbsenceDaysOverLimit(
                        f"Absence days {normalized} exceed the {month_days} days of the payroll month.",
                        employee=item_employee_name(item, language),
                        limit=month_days,
                    )
        old[key] = str(getattr(item, key))
        new[key] = str(normalized)
        setattr(item, key, normalized)
    if "lateness_deduction" in values and Decimal(old["lateness_deduction"]) != Decimal(new["lateness_deduction"]):
        # HR typed this figure, so it is the reviewer's own and the lateness rules never overwrite it
        # (refresh_payroll_figures re-runs the rules for every item that is not pinned this way).
        item.lateness_manual = True
    if "absence_days" in values and Decimal(old["absence_days"]) != Decimal(new["absence_days"]):
        item.absence_leave_reviewed = False
        item.absence_leave_review_fingerprint = None
        # HR typed this figure, so the day weights never replace it on the next refresh (reviewer3 M5, 438ce82).
        item.absence_days_manual = True
    # A reviewed award cannot survive a changed financial basis. Bonuses (including the performance bonus) are not in
    # the overtime basis (basic only), so changing them keeps the approval.
    if any(key in values and Decimal(old[key]) != Decimal(new[key])
           for key in ("overtime_hours",)):
        item.overtime_approved = False
        item.overtime_approved_by = None
        item.overtime_approved_at = None
        if item.overtime_daily_digest is not None:item.overtime_amount=Decimal('0.00')
    if item.overtime_hours <= 0:
        item.overtime_approved = False
        item.overtime_approved_by = None
        item.overtime_approved_at = None
    recompute_payroll_item(item, run)
    # A typed figure can move a line HR already decided on: the decision must say which amount it was made on.
    _record_decision_amounts(db, item, actor)
    _audit(
        db, actor=actor, action="payroll_item_updated", entity_type="payroll_item",
        entity_id=str(item.id), old_value=str(old), new_value=str(new),
        reason="HR administrator edited payroll values.",
    )
    capture_reviewed_figures(db, db.get(PayrollRun, item.payroll_run_id))


def _sync_leave_cash_amount(db: Session, item: PayrollItem) -> None:
    """Writer default (Nov 26; Mo approved the push at 19:00:57, not this choice specifically): leave cash is its own
    payslip line for the month of the payroll item the verified cash-out receipts point to. It is not salary, and it is
    added to the net in the month it is approved (rules item 1, Mo's explicit approval 28 Nov 2026 16:32,
    wamid ...MEI0NTI0MzcA): the line stays separate and the total carries it. One receipt table, read once."""
    from app.leave_cash_payroll_view import verified_cash_liabilities
    total = Decimal(verified_cash_liabilities(db, payroll_item_id=item.id)['total_cash_egp'])
    item.leave_cash_amount = money(total)


def refresh_draft_run_entries(db: Session, run: PayrollRun, actor: str, linked_out: list | None = None) -> int:
    """Bring entries approved after the draft was created into the draft (Mo, 28 Nov 2026 10:46:41, option 1).

    Only a draft or reopened run changes. Staff actions of the run's month are linked to the run and each
    item's reward and sanction totals are rebuilt from the linked actions. An item's advance deduction is set
    to the sum of its unapplied scheduled installments for the month, which is the same figure the close step
    checks.

    An item that already holds a payment still takes a month-charged entry (an advance is deducted in the payroll
    month it was paid in, even when the draft already exists). The carry decision (Mo, 8 Dec 2026 — no
    message id) settles what happens to the part it cannot take, and it is never dropped or refused:
      - The month's whole charge stays on the item, its net never prints below the amount already paid, and the
        difference sits on the item's carried amount. The next month's item takes it once as its own deduction line.
      - An advance installment is never split: when the unpaid remainder cannot collect it whole it moves to the next
        month whole, stays scheduled, and is not recorded as applied.
      - The month approves and closes as usual. A carried amount is named in the audit, on the «مرحَّل» column of the
        run screen and the register, and the entry it came from is not recorded as applied until the whole amount has
        been deducted (payroll rules:16 — item 6, the remainder carries to the next month with a visible note (موافق 26 Nov 2026 16:32, wamid …MEI0NTI0MzcA)).
    Idempotent. Returns the number of items changed.
    """
    if run.status not in {"draft", "reopened"}:
        return 0
    db.flush()  # the session does not autoflush; pending approvals must be visible to the queries below
    items = {i.employee_id: i for i in db.scalars(
        select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).all()}
    changed: set[int] = set()
    linked_actions: dict[int, list] = {}
    loose = db.scalars(select(StaffAction).where(
        StaffAction.payroll_month == run.period_start,
        StaffAction.status == "approved",
        StaffAction.is_financial.is_(True),
        StaffAction.payroll_run_id.is_(None),
        StaffAction.payroll_applied_at.is_(None),
        StaffAction.employee_id.in_(list(items) or [-1]),
    ).with_for_update()).all()
    for action in loose:
        # A paid item is linked too: the entry has to be evaluated and leave a review row either way, instead of
        # sitting approved and unlinked while the month closes.
        action.payroll_run_id = run.id
        changed.add(action.employee_id)
        linked_actions.setdefault(action.employee_id, []).append(action)
        if linked_out is not None:
            linked_out.append((action.employee_id, f"sa:{action.id}"))
    db.flush()
    installments = db.execute(
        select(AdvanceInstallment, AdvanceRequest)
        .join(AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id)
        .where(
            AdvanceInstallment.payroll_month == run.period_start,
            AdvanceInstallment.status == "scheduled",
            AdvanceInstallment.applied_payroll_run_id.is_(None),
            AdvanceRequest.status == "paid",
        )
    ).all()
    due: dict[int, Decimal] = {}
    for installment, advance in installments:
        due[advance.employee_id] = due.get(advance.employee_id, Decimal("0.00")) + Decimal(installment.amount)
    if linked_out is not None:
        for installment, advance in installments:
            linked_out.append((advance.employee_id, f"ai:{installment.id}"))
    for installment, advance in _leaver_later_installments(db, run, set(items)):
        due[advance.employee_id] = due.get(advance.employee_id, Decimal("0.00")) + Decimal(installment.amount)
        if linked_out is not None:
            linked_out.append((advance.employee_id, f"ai:{installment.id}"))
    paid_by_employee: dict[int, Decimal] = {}
    pending_paid_audits: dict[int, dict] = {}
    installments_by_employee: dict[int, list] = {}
    for installment, advance in installments:
        installments_by_employee.setdefault(advance.employee_id, []).append(installment)
    for employee_id, item in items.items():
        linked = db.scalars(select(StaffAction).where(
            StaffAction.payroll_run_id == run.id,
            StaffAction.employee_id == employee_id,
            StaffAction.status == "approved",
            StaffAction.is_financial.is_(True),
        )).all()
        reward = money(sum((Decimal(a.amount) for a in linked if a.kind == "reward"), Decimal("0.00")))
        sanction = money(sum((Decimal(a.amount) for a in linked if a.kind != "reward"), Decimal("0.00")))
        advance = money(due.get(employee_id, Decimal("0.00")))
        current = tuple(money(Decimal(str(v or 0)))
                        for v in (item.staff_reward_amount, item.staff_sanction_amount, item.advance_deduction))
        if current == (reward, sanction, advance):
            continue
        paid_total, _due, _status = payment_totals(db, item)
        if paid_total <= 0:
            item.staff_reward_amount, item.staff_sanction_amount, item.advance_deduction = reward, sanction, advance
            changed.add(employee_id)
            continue
        # A recorded payment freezes the figures the reviewer saw, so an entry approved afterwards must still have an
        # explicit fate. The month's charge stays whole on the item, the recorded payment covers what it covered, and
        # whatever it left undeducted is carried to the next month by name instead of being dropped or refusing the
        # close (payroll rules:16 — item 6: deduct what the item takes, carry the rest, the month still
        # closes).
        # The stored net can be behind the figures (a lateness rule re-run, an absence day added), so the numbers
        # this branch reports are taken from the figures as they stand now, not from the stale column.
        recompute_payroll_item(item, run)
        before = money(Decimal(item.net_pay))
        remaining = money(max(Decimal("0.00"), before - paid_total))
        reward_added = money(reward - current[0])
        sanction_added = money(sanction - current[1])
        advance_added = money(advance - current[2])
        entries = ", ".join(f"#{a.id} ({a.kind} {money(Decimal(a.amount or 0))})"
                            for a in linked_actions.get(employee_id, [])) or "none linked in this pass"
        capacity = money(remaining + max(Decimal("0.00"), reward_added))
        carried_advance = money(Decimal("0.00"))
        if advance_added > capacity:
            # An installment is never split: when the remainder cannot collect it whole it moves to the next month
            # whole, stays scheduled, and is not recorded as applied (Mo, 8 Dec 2026 — no message id).
            carried_advance = advance_added
            _move_installments_forward(
                db, run,
                [row for row in installments_by_employee.get(employee_id, [])
                 if row.payroll_month == run.period_start and row.applied_payroll_run_id is None],
                actor, "The item already carries a recorded payment that cannot take the installment whole",
            )
        item.staff_reward_amount = reward
        item.staff_sanction_amount = sanction
        item.advance_deduction = money(current[2] + advance_added - carried_advance)
        taken = money(min(sanction_added, money(max(Decimal("0.00"), capacity - carried_advance))))
        carried_sanction = money(sanction_added - taken)
        paid_by_employee[employee_id] = paid_total
        # The audit row is written after the recompute and the payment floor below, never from the arithmetic above:
        # the figure it names has to be the one the item stores. A sanction approved after the payment is rounded on
        # the item, so an audit built from the rounded net named 4899.50 for an item holding 4899.00.
        pending_paid_audits[employee_id] = dict(
            action=("payroll_paid_item_deduction_carried"
                    if money(carried_sanction + carried_advance) else "payroll_paid_item_deduction_applied"),
            entity_id=str(item.id), old_value=str(before),
            reason=(
                f"{item.employee_code_snapshot}: the item already carries a recorded payment of {paid_total} and "
                f"{remaining} remained unpaid, so {taken} of the {sanction_added} sanction approved afterwards comes "
                f"off it and {carried_sanction} is carried to the next month as its own line"
                + (f"; the {carried_advance} installment moves whole to the next month and stays scheduled"
                   if carried_advance else "")
                + f" (entries: {entries})."
                if money(carried_sanction + carried_advance) else
                f"{item.employee_code_snapshot}: the item already carries a recorded payment of {paid_total}, so the "
                f"figures are frozen; the {money(sanction_added + advance_added - reward_added)} approved afterwards "
                f"came off the unpaid remainder of {remaining} instead."
            ),
        )
        if (reward, sanction, money(current[2] + advance_added - carried_advance)) != current:
            changed.add(employee_id)
    for employee_id in changed:
        recompute_payroll_item(items[employee_id], run)
        _record_decision_amounts(db, items[employee_id], actor)
        paid_total = paid_by_employee.get(employee_id)
        if paid_total:
            # The payment is the truth of what the employee holds: the net never prints below the amount already
            # paid, and the difference between the two is the amount the payment left undeducted. It carries on the
            # existing «مرحَّل» column, and the next month's item picks it up once as its own deduction line
            # (payroll rules:16 — item 6 carry, and final-review choices:41 — the net prints the amount actually paid).
            item = items[employee_id]
            recomputed = money(Decimal(item.net_pay))
            if paid_total > recomputed:
                item.carried_out_amount = money(Decimal(item.carried_out_amount or 0) + paid_total - recomputed)
                item.net_pay = paid_total
    for employee_id, entry in pending_paid_audits.items():
        _audit(
            db, actor=actor, action=entry["action"], entity_type="payroll_item", entity_id=entry["entity_id"],
            old_value=entry["old_value"], new_value=str(money(Decimal(items[employee_id].net_pay))),
            reason=entry["reason"],
        )
    if changed:
        _audit(
            db, actor=actor, action="payroll_draft_entries_refreshed", entity_type="payroll_run",
            entity_id=str(run.id), old_value=None, new_value=str(len(changed)),
            reason="Entries approved after the draft was created were added to the draft.",
        )
    return len(changed)


def refresh_draft_for_month(db: Session, month: date, actor: str) -> int:
    run = db.scalar(select(PayrollRun).where(PayrollRun.period_start == month).with_for_update())
    return refresh_draft_run_entries(db, run, actor) if run is not None else 0


def move_left_out_entries_to_next_month(db: Session, run: PayrollRun, actor: str) -> int:
    """An approved entry of this month whose employee has no item in the run is not lost.

    The month is about to lock, so the entry moves to the next month with its original month as the
    retroactive label and an audit row (Mo, 23:41:38 on 27 Nov 2026, read in meaning: never refused or lost).
    """
    from app.open_month import next_month
    # Do not remove this flush. The query below asks which approved entries are still detached from a run, and the
    # entries this same request just applied are only pending on a session with autoflush off. Without it an applied
    # entry still looks loose, gets carried to the next month a second time, and the month pays it twice (review of
    # D10, 9 Dec 2026). The carry safety depends on this line.
    db.flush()
    loose = db.scalars(select(StaffAction).where(
        StaffAction.payroll_month == run.period_start,
        StaffAction.status == "approved",
        StaffAction.is_financial.is_(True),
        StaffAction.payroll_run_id.is_(None),
        StaffAction.payroll_applied_at.is_(None),
    ).with_for_update()).all()
    target = next_month(run.period_start)
    for action in loose:
        _audit(
            db, actor=actor, action=f"{action.kind}_month_moved", entity_type="staff_action",
            entity_id=str(action.id), old_value=str(action.payroll_month), new_value=str(target),
            reason="The employee has no open item in the approved payroll run (no item, or the item is already paid); moved to the next month with a label.",
        )
        action.retroactive_for_month = action.retroactive_for_month or run.period_start
        action.payroll_month = target
    return len(loose) + _move_left_out_installments(db, run, target, actor)


def _move_left_out_installments(db: Session, run: PayrollRun, target, actor: str) -> int:
    """A scheduled installment of this month whose employee has no item in the run is not lost either.

    It moves to the next month; when that advance already has an installment there, the amount is added to
    it and this row is cancelled (one row per advance and month). Every move is audited.
    """
    employee_ids = set(db.scalars(select(PayrollItem.employee_id).where(PayrollItem.payroll_run_id == run.id)).all())

    def _ended_service_ids():
        # Item 4: an employee whose service has ended never slides: his unpaid parts stay put and stay visible (no month-by-month drift).
        had = select(EmployeeServicePeriod.employee_id)
        open_ = select(EmployeeServicePeriod.employee_id).where(
            or_(EmployeeServicePeriod.end_date.is_(None), EmployeeServicePeriod.end_date > run.period_end))
        return had.where(EmployeeServicePeriod.employee_id.not_in(open_))

    rows = db.scalars(
        select(AdvanceInstallment)
        .join(AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id)
        .where(
            AdvanceInstallment.payroll_month == run.period_start,
            AdvanceInstallment.status == "scheduled",
            AdvanceInstallment.applied_payroll_run_id.is_(None),
            AdvanceRequest.status == "paid",
            AdvanceRequest.employee_id.not_in(employee_ids or {-1}),
            AdvanceRequest.employee_id.not_in(_ended_service_ids()),
        )
        .with_for_update()
    ).all()
    return _move_installments_forward(
        db, run, list(rows), actor, "The employee has no open item in the approved payroll run")


def _move_installments_forward(db: Session, run: PayrollRun, rows, actor: str, why: str) -> int:
    """Move installment rows of this month to the next one, merging into a row that is already there.

    Used both for an employee with no open item in the run and for an item whose recorded payment cannot take the
    installment whole: the amount is never split and never dropped, and every move is audited.
    """
    from app.open_month import next_month
    target = next_month(run.period_start)
    moved = 0
    for row in rows:
        nxt = db.scalar(select(AdvanceInstallment).where(
            AdvanceInstallment.advance_request_id == row.advance_request_id,
            AdvanceInstallment.payroll_month == target,
        ).with_for_update())
        if nxt is not None and nxt.status == "scheduled" and nxt.applied_payroll_run_id is None:
            nxt.amount = money(Decimal(nxt.amount) + Decimal(row.amount))
            row.status = "cancelled"
            row.cancelled_at = utcnow()
            note = f"merged into installment {nxt.id} of {target}"
        elif nxt is None:
            row.payroll_month = target
            note = f"moved to {target}"
        else:
            continue  # the next month is already applied: left for HR, close reports it
        _audit(
            db, actor=actor, action="advance_installment_month_moved", entity_type="advance_installment",
            entity_id=str(row.id), old_value=str(run.period_start), new_value=str(target),
            reason=f"{why}; {note}.",
        )
        moved += 1
    return moved


def _carry_advance_difference(db: Session, run: PayrollRun, item: PayrollItem, difference: Decimal,
                              actor: str, rows=()) -> StaffAction | None:
    """A difference between the advance the item holds and the installments this month scheduled becomes money.

    An installment changed after the payroll was approved leaves a difference behind, and a pound never lives in the
    audit log alone. Money the employee paid over goes back onto the advance's own balance: the month's installment
    records what the payroll actually deducted, the remaining balance falls by the difference, and the coming
    installments are reduced when they would collect more than that balance (Mo, 8 Dec 2026 — no message
    id). Money still owed to the hotel becomes a draft deduction in the next month that waits for HR's approval, so
    it stays visible until someone decides.
    """
    from app.open_month import next_month
    amount = money(abs(difference))
    if amount <= 0:
        return None
    if difference > 0:          # the item holds more than this month scheduled, so the employee paid over
        return _credit_advance_difference(db, run, item, amount, actor, rows)
    target = next_month(run.period_start)
    credit = False
    action = StaffAction(
        employee_id=item.employee_id,
        kind="reward" if credit else "sanction",
        category="financial_reward" if credit else "salary_deduction",
        # The row is shown in an Arabic-first table, so its title and reason are catalog entries: the phrase is a
        # catalog key and the month it came from rides the retroactive month, which the screen prints beside it
        # (under the wording decision of 5 Dec 2026).
        title=CARRIED_ADVANCE_TITLE,
        is_financial=True,
        amount=amount,
        payroll_month=target,
        retroactive_for_month=run.period_start,
        status="approved" if credit else "draft",
        approved_by=actor if credit else None,
        approved_at=utcnow() if credit else None,
        created_by=actor,
        reason=CARRIED_ADVANCE_REASON,
    )
    db.add(action)
    db.flush()
    _audit(
        db, actor=actor, action="payroll_advance_difference_carried", entity_type="staff_action",
        entity_id=str(action.id), old_value=str(money(difference)), new_value=str(target),
        reason=(f"{item.employee_code_snapshot}: the advance difference of {money(difference)} from "
                f"{run.period_start:%Y-%m} (run #{run.id}) is carried to {target:%Y-%m} as "
                + ("an approved reward" if credit else "a deduction waiting for approval")
                + f" (entry #{action.id}). The item holds {money(Decimal(item.advance_deduction))} while the "
                  f"installments scheduled for that month come to "
                  f"{money(Decimal(item.advance_deduction) - difference)}."),
    )
    return action


def _advance_outstanding(db: Session, advance) -> Decimal:
    """What is left on one advance: its amount less every installment the payroll has applied."""
    applied = db.scalar(select(func.coalesce(func.sum(AdvanceInstallment.amount), 0)).where(
        AdvanceInstallment.advance_request_id == advance.id,
        AdvanceInstallment.status == "applied")) or 0
    return max(Decimal("0.00"), money(Decimal(advance.amount) - Decimal(str(applied))))


def _reconcile_future_installments(db: Session, advance, run: PayrollRun) -> list:
    """Keep the coming installments equal to what is left on the advance, never above it.

    After a difference is credited the plan can collect more than the balance; the earliest coming installments are
    reduced by the excess, and a row that would fall to nothing is cancelled instead of carrying a zero amount.
    """
    # The installment status changes made just above are pending on a session with autoflush off, so the balance would
    # count only what the database already holds and the excess would come out zero.
    db.flush()
    balance = _advance_outstanding(db, advance)
    future = db.scalars(
        select(AdvanceInstallment).where(
            AdvanceInstallment.advance_request_id == advance.id,
            AdvanceInstallment.status == "scheduled",
            AdvanceInstallment.applied_payroll_run_id.is_(None),
            AdvanceInstallment.payroll_month > run.period_start,
        ).order_by(AdvanceInstallment.payroll_month, AdvanceInstallment.installment_number).with_for_update()
    ).all()
    excess = money(sum((Decimal(row.amount) for row in future), Decimal("0.00")) - balance)
    reduced = []
    for row in future:
        if excess <= 0:
            break
        amount = money(Decimal(row.amount))
        if amount <= excess:
            row.status = "cancelled"
            row.cancelled_at = utcnow()
            excess = money(excess - amount)
            reduced.append(f"#{row.id} cancelled ({amount})")
        else:
            row.amount = money(amount - excess)
            reduced.append(f"#{row.id} {amount} -> {money(Decimal(row.amount))}")
            excess = money(Decimal("0.00"))
    return reduced


def _draft_excess_advance_reward(db: Session, run: PayrollRun, item: PayrollItem, amount: Decimal,
                                 actor: str) -> StaffAction:
    """The part of the difference that is more than the whole remaining balance waits for HR, never auto-approved."""
    from app.open_month import next_month
    target = next_month(run.period_start)
    action = StaffAction(
        employee_id=item.employee_id,
        kind="reward",
        category="financial_reward",
        title=EXCESS_ADVANCE_TITLE,
        is_financial=True,
        amount=money(amount),
        payroll_month=target,
        retroactive_for_month=run.period_start,
        status="draft",
        created_by=actor,
        reason=EXCESS_ADVANCE_REASON,
    )
    db.add(action)
    db.flush()
    _audit(
        db, actor=actor, action="payroll_advance_excess_reward_drafted", entity_type="staff_action",
        entity_id=str(action.id), old_value=str(money(amount)), new_value=str(target),
        reason=(f"{item.employee_code_snapshot}: {money(amount)} of the advance difference from "
                f"{run.period_start:%Y-%m} (run #{run.id}) is more than the balance left on the advance, so it waits "
                f"as a draft reward for HR's approval (entry #{action.id})."),
    )
    return action


def _credit_advance_difference(db: Session, run: PayrollRun, item: PayrollItem, amount: Decimal, actor: str,
                               rows) -> StaffAction | None:
    """Money the payroll took above the schedule goes back onto the advance's own balance.

    The month's installment records what the payroll actually deducted, so the advance's remaining balance falls by
    the difference and the coming installments are reduced when they would collect more than that balance. A
    difference bigger than the whole remaining balance does not stop the close: the balance is taken to zero and the
    rest waits as a draft reward for HR (Mo, 8 Dec 2026 — no message id).
    """
    # The caller changed installment rows and, on a session with autoflush off (app/db.py), those changes are still
    # pending, so every read below would see the state before them.
    db.flush()
    remaining = money(amount)
    credited = money(Decimal("0.00"))
    touched = []
    for row in sorted(rows, key=lambda r: (r.payroll_month, r.installment_number)):
        if remaining <= 0:
            break
        advance = db.get(AdvanceRequest, row.advance_request_id)
        if advance is None:
            continue
        room = min(remaining, _advance_outstanding(db, advance))
        if room <= 0:
            continue
        row.amount = money(Decimal(row.amount) + room)
        remaining = money(remaining - room)
        credited = money(credited + room)
        touched.append((advance, row))
    reduced = []
    for advance, _row in touched:
        reduced.extend(_reconcile_future_installments(db, advance, run))
    drafted = _draft_excess_advance_reward(db, run, item, remaining, actor) if remaining > 0 else None
    if credited > 0:
        _audit(
            db, actor=actor, action="advance_difference_credited_to_balance",
            entity_type="advance_request",
            entity_id=str(touched[0][0].id) if touched else None,
            old_value=str(money(amount)), new_value=str(credited),
            reason=(f"{item.employee_code_snapshot}: the advance difference of {money(amount)} from "
                    f"{run.period_start:%Y-%m} (run #{run.id}) went back to the advance balance; "
                    + ", ".join(f"installment #{row.id} now records {money(Decimal(row.amount))}" for _a, row in touched)
                    + (f"; coming installments reduced: {', '.join(reduced)}" if reduced else "")
                    + (f"; {money(remaining)} is more than the balance left and waits as a draft reward for HR "
                       f"(entry #{drafted.id})" if drafted is not None else "")
                    + "."),
        )
    return drafted


def _record_carried_sanction_collection(db: Session, run: PayrollRun, items, actor: str, now) -> int:
    """A sanction carried out of an earlier month is collected here, so record that it was.

    The carried amount arrives on the item's carried-in deduction. When this month closes, the sanction that stayed
    unapplied in the month it came from is marked applied once the two months together have deducted the whole amount,
    and an audit row names the employee, the amount and the run that collected it (Mo, 8 Dec 2026 — no
    message id).
    Idempotent: an action already marked applied is never counted twice.
    """
    marked = 0
    for item in items:
        if money(Decimal(item.carried_in_deduction or 0)) <= 0:
            continue
        previous = db.scalar(
            select(PayrollItem)
            .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
            .where(PayrollItem.employee_id == item.employee_id, PayrollRun.period_start < run.period_start)
            .order_by(PayrollRun.period_start.desc())
            .limit(1)
        )
        if previous is None:
            continue
        previous_run = db.get(PayrollRun, previous.payroll_run_id)
        previous_carried = money(Decimal(previous.carried_out_amount or 0))
        collected_now = money(previous_carried - money(Decimal(item.carried_out_amount or 0)))
        if previous_run is None or previous_carried <= 0 or collected_now <= 0:
            continue
        # The carried amount is the month's whole shortfall, so part of what this month collected settled the advance
        # that was also carried, not the sanction. Only what is left of the collection once the non-sanction share is
        # covered is sanction money (HYP-1, 9 Dec 2026): counting the whole collection marked a sanction applied with
        # money that paid a loan, and left the sanction silently written off.
        previous_sanction = money(Decimal(previous.staff_sanction_amount or 0))
        sanction_carried = money(min(previous_sanction, previous_carried))
        non_sanction_carried = money(previous_carried - sanction_carried)
        sanction_collected = money(max(Decimal("0.00"), collected_now - non_sanction_carried))
        if sanction_collected <= 0:
            continue
        # What the month it came from already took off the pay, plus the sanction part of what this month collected.
        available = money(max(Decimal("0.00"), previous_sanction - previous_carried) + sanction_collected)
        actions = db.scalars(select(StaffAction).where(
            StaffAction.employee_id == item.employee_id,
            # A line the closed month could not deduct moved to the next month with its original month as the
            # retroactive label (HYP-2), so both columns have to be read here or the collection never finds it.
            or_(StaffAction.payroll_month == previous_run.period_start,
                StaffAction.retroactive_for_month == previous_run.period_start),
            StaffAction.status == "approved",
            StaffAction.is_financial.is_(True),
            StaffAction.kind != "reward",
            StaffAction.payroll_applied_at.is_(None),
        ).order_by(StaffAction.id)).all()
        for action in actions:
            amount = money(Decimal(action.amount or 0))
            if available < amount:
                break
            available = money(available - amount)
            action.payroll_applied_at = now
            marked += 1
            _audit(
                db, actor=actor, action="payroll_carried_sanction_collected", entity_type="staff_action",
                entity_id=str(action.id), old_value=str(amount), new_value=str(run.id),
                reason=(f"{item.employee_code_snapshot}: the {amount} sanction from {previous_run.period_start:%Y-%m} "
                        f"was collected by payroll run #{run.id} for {run.period_start:%Y-%m}; {collected_now} of it "
                        f"arrived as the carried deduction and the rest came off the pay of "
                        f"{previous_run.period_start:%Y-%m}."),
            )
    return marked


def _move_unapplied_entry_to_next_month(db: Session, run: PayrollRun, action: StaffAction,
                                        item: PayrollItem, actor: str) -> None:
    """A line the closing month could not deduct leaves that run instead of freezing on a locked month (HYP-2).

    The month is about to lock, so the entry loses the run that could not apply it, keeps the month it came from
    (both as its payroll month and as its retroactive label), and waits for the month that collects the carried
    amount to mark it applied (see _record_carried_sanction_collection). It is not charged a second time: the money
    it could not deduct is already the carried-in deduction of the next item. The locked month never changes again.
    """
    original = action.retroactive_for_month or run.period_start
    _audit(db, actor=actor, action=f"{action.kind}_month_moved", entity_type="staff_action",
           entity_id=str(action.id), old_value=str(run.id), new_value=str(action.payroll_month),
           reason=(f"{item.employee_code_snapshot}: {run.period_start:%Y-%m} closed without deducting entry "
                   f"#{action.id} ({action.kind} {Decimal(action.amount or 0)}), so it is detached from that run and "
                   f"keeps {original:%Y-%m} as the month it came from; the month that collects the carried amount "
                   f"marks it applied."))
    action.retroactive_for_month = original
    action.payroll_run_id = None


def _approval_today() -> date:
    from app.open_month import today_cairo
    return today_cairo()


class PayrollMonthNotEndedError(ValueError):
    """Payroll cannot be approved before its month has fully ended."""


FIGURE_FIELDS = (
    'salary_basis', 'base_salary', 'attendance_bonus', 'performance_bonus', 'occupancy_bonus',
    'other_bonus', 'staff_reward_amount', 'overtime_amount', 'leave_cash_amount',
    'absence_deduction', 'lateness_deduction', 'insurance_share', 'taxes', 'other_deductions',
    'advance_deduction', 'staff_sanction_amount', 'carried_in_deduction', 'net_pay', 'carried_out_amount',
)


def _item_figures(item) -> tuple:
    """Every money figure a reviewer sees on the run screen, to the piastre."""
    return tuple(money(Decimal(str(getattr(item, field, 0) or 0))) for field in FIGURE_FIELDS)


def _seen_marks(keys) -> dict:
    """The seen-entry marks of one review row, in either shape it was stored in.

    Rows written by ec9bcd3 hold a JSON list; later rows hold a JSON object of kind to count. The old shape is a
    record of the same thing, not a corrupt row: reading it as an empty mark set lets the approval compare figures
    instead of failing with an AttributeError and a 500 page (RF-1, 8 Dec 2026).
    """
    if not keys:
        return {}
    try:
        body = json.loads(keys)
    except ValueError:
        return {}
    if isinstance(body, dict):
        return body
    if isinstance(body, list):
        # ec9bcd3 stored the entries themselves ("sa:12", "ai:7"); the object shape stores the highest id of each
        # kind. Read as an empty record, every entry the reviewer had already seen looked new, and the approval
        # refused a month nobody had changed after the screen (10 Dec 2026, Muse defect 1 on :1885). The list
        # adds up to the same watermark: the highest id of each kind it names.
        marks: dict = {}
        for key in body:
            kind, _, ident = str(key).partition(":")
            if kind and ident.isdigit():
                marks[kind] = max(int(marks.get(kind, 0)), int(ident))
        return marks
    return {}


class PayrollReviewRecordMissingError(ValueError):
    """The approval has no review record for at least one item, so there is nothing to compare that item against."""

    def __init__(self, employees):
        self.employees = list(employees)
        super().__init__(
            "مفيش سجل مراجعة لأرقام البند: " + "، ".join(self.employees) + ". افتح شاشة المسير عشان تتسجل الأرقام ثم اعتمد."
        )


PAYMENT_NOT_WHOLE_POUNDS = "الدفعة لازم تكون جنيه صحيح."
# A remainder of half a pound or less is not a real debt (answering the review's PS-2). The net is
# stored in whole pounds, so a run closed before 8 Dec 2026 can hold a half pound the payslip prints as a whole pound;
# a whole-pound payment can never settle it, and the item would stay part-paid for ever. The rule is a payment rule,
# not a migration: no stored figure is rewritten, and the difference is written to the audit log so it is visible.
PAYMENT_ROUNDING_TOLERANCE = Decimal("0.50")


class PayrollPaymentNotWholePoundsError(ValueError):
    """A recorded payment is a whole number of pounds, like every other figure of the payroll.

    The net, the payslip and the register print whole pounds, so a payment with piastres would be recorded as an
    amount nobody can match against the sheet (refuse rather than round, so the record is exactly
    what was handed over).
    """


# The carried-advance row is shown in an Arabic-first table, so its title and reason are catalog entries
# (under the wording decision of 5 Dec 2026).
CARRIED_ADVANCE_TITLE = "فرق سلفة مرحّل من مسير"
CARRIED_ADVANCE_REASON = "فرق ناتج عن تعديل قسط السلفة بعد اعتماد مسير الشهر السابق."
# The excess above the whole remaining balance is not an approved reward any more: it waits as a draft for HR.
EXCESS_ADVANCE_TITLE = "زيادة سداد سلفة مستنية موافقة"
EXCESS_ADVANCE_REASON = "زيادة ناتجة عن تعديل قسط السلفة بعد اعتماد المسير، وأكبر من الرصيد الباقي على السلفة."


class AdvanceDeductionsChangedError(ValueError):
    """Close refuses because the advance deduction moved after the draft was prepared (not because the run is unapproved)."""


class PayrollFiguresChangedError(ValueError):
    """Decision 11: recomputing would change figures the reviewer already looked at."""

    def __init__(self, employees):
        self.employees = list(employees)
        super().__init__('The figures changed since the review. Approval was not done.')


def _seen_entry_keys(db: Session, run: PayrollRun) -> str:
    """The highest financial-entry ids that existed when the screen was recorded.

    An approval refuses a change caused by an entry numbered above this watermark. Ids are assigned in the order the
    entries are created, so they order "before" and "after" the screen without comparing clocks across columns and
    drivers, which was wrong when it was tried.
    """
    # The watermark is only as good as the database's view: a StaffAction or an AdvanceInstallment added in this
    # request and not yet flushed would be invisible here, so the watermark would come out lower than the truth and
    # the later approval would refuse a change nobody made. The flush belongs to this function, not to its callers.
    db.flush()
    action_max = db.scalar(select(func.max(StaffAction.id))) or 0
    installment_max = db.scalar(select(func.max(AdvanceInstallment.id))) or 0
    return json.dumps({"sa": int(action_max), "ai": int(installment_max)})


def _figures_as_json(figures: tuple) -> str:
    return json.dumps([str(value) for value in figures])


def _figures_from_json(raw: str) -> tuple:
    return tuple(Decimal(str(value)) for value in json.loads(raw))


def capture_reviewed_figures(db: Session, run: PayrollRun | None, actor: str | None = None) -> None:
    """Record the figures the run screen shows, which is what decision 11 compares an approval against.

    These are the figures the items hold, written in one pass for the whole run. Recomputing here was wrong three ways
    and CI run 47962370448 on 1159463 caught all three: it re-read the absence days HR typed by hand and zeroed them on
    any item edit, it ran the month's lateness limits twice on the create path, and it cost a query per item on every
    save, which took the close statement count from 137 to 360 at twenty employees. What the approval needs is the
    record of what was on the screen, and the screen shows the stored figures.
    """
    if run is None or run.status not in {"draft", "reopened"}:
        return
    items = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).all()
    if not items:
        return
    existing = {
        row.item_id: row
        for row in db.scalars(
            select(PayrollReviewFigure).where(PayrollReviewFigure.payroll_run_id == run.id)
        ).all()
    }
    now = utcnow()
    seen = _seen_entry_keys(db, run)
    inserts: list[dict] = []
    updates: list[dict] = []
    for item in items:
        raw = _figures_as_json(_item_figures(item))
        row = existing.get(item.id)
        if row is None:
            inserts.append({"payroll_run_id": run.id, "item_id": item.id, "figures": raw,
                            "seen_entries": seen, "captured_at": now})
        elif row.figures != raw or row.seen_entries != seen:
            updates.append({"b_id": row.id, "b_figures": raw, "b_seen": seen, "b_captured_at": now})
    table = PayrollReviewFigure.__table__
    if inserts:
        db.execute(insert(table), inserts)
    if updates:
        db.execute(
            update(table)
            .where(table.c.id == bindparam("b_id"))
            .values(figures=bindparam("b_figures"), seen_entries=bindparam("b_seen"),
                    captured_at=bindparam("b_captured_at")),
            updates,
        )
    db.flush()


def reviewed_snapshot(db: Session, run: PayrollRun) -> dict:
    """The figures the reviewer actually saw and when they saw them, as last recorded for this run."""
    return {
        row.item_id: (_figures_from_json(row.figures), row.seen_entries)
        for row in db.scalars(
            select(PayrollReviewFigure).where(PayrollReviewFigure.payroll_run_id == run.id)
        ).all()
    }


def _refresh_item_lateness(db: Session, items, run: PayrollRun) -> None:
    """Re-run the month's lateness rules for every item whose figure is not HR's own.

    The rules run once, when the run is created. A P15 or P120 assigned afterwards, a waiver added
    afterwards, or one more late event that flips the 9 counter then leaves the stored deduction stale, and
    nothing else would notice: recompute_payroll_item only reads the stored figure, so the draft and the
    approval keep the old money and decision 11 never fires. Re-running the rules here makes the change show
    up as a changed figure instead. An item whose lateness deduction HR typed (lateness_manual) is left
    exactly as typed: that figure is the reviewer's own by design.
    """
    if run.status not in {"draft", "reopened"}:
        return
    from app.attendance_excel_only import flagged_ids
    from app.lateness_permission_service import load_lateness_permissions_bulk, load_lateness_waivers_bulk
    from app.overtime_day_award import item_has_payment

    candidates = [item for item in items if not item.lateness_manual]
    if not candidates:
        return
    employee_ids = [item.employee_id for item in candidates]
    start, end = run.period_start, run.period_end
    records: dict[int, list] = {}
    for record in db.scalars(select(AttendanceDailyRecord).where(
        AttendanceDailyRecord.employee_id.in_(employee_ids),
        AttendanceDailyRecord.work_date >= start,
        AttendanceDailyRecord.work_date <= end,
        AttendanceDailyRecord.status == "approved",
    )):
        records.setdefault(record.employee_id, []).append(record)
    periods: dict[int, list] = {}
    for period in db.scalars(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id.in_(employee_ids),
        EmployeeServicePeriod.start_date <= end,
        or_(EmployeeServicePeriod.end_date.is_(None), EmployeeServicePeriod.end_date >= start),
    )):
        periods.setdefault(period.employee_id, []).append(period)
    days_in_month = monthrange(start.year, start.month)[1]
    permissions = load_lateness_permissions_bulk(db, employee_ids, start, end)
    waivers = load_lateness_waivers_bulk(db, employee_ids, start, end)
    excel_only = flagged_ids(db, start)  # the flag in force in the month being re-run (ATT-1)
    for item in candidates:
        if item_has_payment(db, item.id):
            continue  # an existing paid snapshot stays frozen
        if item.employee_id in excel_only:
            # Excel-only attendance gives no lateness or early-leave deduction (Mo, 2 Dec 18:17).
            item.late_minutes, item.early_minutes, item.lateness_deduction = 0, 0, Decimal("0.00")
            continue
        employed_days = _active_days(periods.get(item.employee_id, []), start, end)
        # Same function as the create path, so the two cannot drift; zero employed days takes the floor of 1
        # rather than the full-month 9, since such an item can carry no event anyway.
        cancel_at, tolerated_limit = month_lateness_limits(employed_days, days_in_month)
        late, early, deduction, charged_days = _attendance_lateness(
            records.get(item.employee_id, []),
            Decimal(item.salary_basis),
            Decimal(item.daily_hours),
            permissions.get(item.employee_id, {}),
            waivers.get(item.employee_id, (set(), False)),
            cancel_at,
            tolerated_limit,
        )
        # The same days are stored here as at creation, so a draft month re-priced on approval still charges each
        # day at the rate in force on it.
        deduction = _rewrite_lateness_day_rates(
            db, item, Decimal(item.salary_basis),
            _month_basic_changes(db, item.employee_id, start, end), charged_days, Decimal(item.daily_hours),
        )
        item.late_minutes, item.early_minutes, item.lateness_deduction = late, early, deduction


def _refresh_item_absence_days(db: Session, items, run: PayrollRun) -> None:
    """Re-read the absence days from the day register's current weights, for every item HR did not type.

    The days were written once, when the run was created, so a weight raised to 2 on a draft month never reached the
    salary: the department workbook reads the live weights and showed two days while payroll still deducted one
    (reviewer3 M5 on 438ce82). Only draft and reopened runs change; a month HR typed the figure on keeps it.
    """
    if run.status not in {"draft", "reopened"}:
        return
    from app.overtime_day_award import item_has_payment

    for item in items:
        if getattr(item, "absence_days_manual", False):
            continue
        if item_has_payment(db, item.id):
            # A paid item's figures are frozen, its day rows with them: rewriting the rows alone would leave the
            # payslip's day-detail note rebuilt from days the frozen deduction was never priced on, so the note could
            # print 857 beside a deduction line of 900. Same guard as _refresh_item_lateness (10 Dec 2026).
            continue
        item.absence_days = absence_days_for_period(db, item.employee_id, run.period_start, run.period_end)
        _rewrite_absence_day_rates(db, item, run.period_start, run.period_end)


def refresh_payroll_figures(db: Session, run: PayrollRun, items=None, before=None) -> list[str]:
    """Recompute a draft/reopened run's items and report the employees whose figures changed.

    The recompute itself is unchanged; this only makes its effect visible instead of silent. Used by approval
    (which refuses when the list is not empty) and by the refusal path (which saves the refreshed figures).

    `before` is the snapshot the reviewer looked at, taken before anything in this approval touched the items.
    Approval passes it because refresh_draft_run_entries runs first and recomputes the items it changes: taken
    afterwards, that snapshot would already hold the new reward, sanction or advance, and decision 11 could never
    fire for them (reviewer3 M4 on 438ce82).
    """
    if items is None:
        items = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).all()
    _refresh_item_lateness(db, items, run)
    _refresh_item_absence_days(db, items, run)
    changed = []
    for item in items:
        from app.overtime_day_award import item_has_payment
        paid = item_has_payment(db, item.id)
        if not paid:
            if run.overtime_daily_required or item.overtime_daily_digest is not None:
                from app.overtime_day_award import verify_monthly_snapshot
                verify_monthly_snapshot(db, item)
            _sync_leave_cash_amount(db, item)
            before_figures = before.get(item.id) if before is not None else None
            if before_figures is None:
                before_figures = _item_figures(item)
            recompute_payroll_item(item, run)
            _record_decision_amounts(db, item, "system")
            if _item_figures(item) != before_figures:
                changed.append(item.employee_code_snapshot)
        # The paid snapshot stays frozen - its figures are not recomputed above - but the carry out of it is still
        # checked: a sanction or an entry approved after the month was reopened moves that figure, and a later month
        # that already holds a payment can never take the difference. Skipping the check with the recompute let the
        # amount leave the month with no debt, no applied entry and nothing on the next month's line
        # (10 Dec 2026, from Grok's run on 0d52d2f2).
        later = _later_item(db, item, run)
        if later is not None and money(Decimal(later.carried_in_deduction or 0)) != money(Decimal(item.carried_out_amount or 0)):
            raise ValueError(
                f"Carried deduction changed for employee #{item.employee_id} but a later month already exists; "
                "the later month must be recreated first."
            )
    if before is None:
        # Nothing is being approved here, so this refresh is saving figures for a screen: that is the review.
        capture_reviewed_figures(db, run)
    return changed


def _daily_overtime_evidence(db: Session, items) -> bool:
    """True when the month holds a daily overtime ledger for any of its items.

    The run is created with the daily requirement on, before any item or day exists, so the flag has to follow the
    evidence: a month whose overtime is monthly only must not be sent back for day-by-day review, on approval or on
    reopen (Mo's answer "اعمل الصح" at 9:02 to question 14 of the 8 Dec 2026 list: monthly overtime already approved
    does not need a day-by-day review when the month is reopened to fix something).

    This flag is not the monthly overtime rule and never decides it alone: an unchanged monthly figure passes, a new or
    changed one is compared with the recorded attendance surplus (see overtime_day_award.check_monthly_overtime).
    """
    from app.overtime_day_award import current_awards

    return any(it.overtime_daily_digest is not None or current_awards(db, it.id) for it in items)


def refresh_identity_snapshots(db: Session, run: PayrollRun, *, actor: str) -> list[str]:
    """Bring each item's position and department snapshots up to the employee's current values.

    Money already follows a change made mid-month (a basic salary change is split by date), but the sheet described the
    employee as they were when the draft was created: an employee promoted on the 15th, in a run drafted on the 5th and
    approved on the 30th, was handed a payslip carrying the old title. the decision of 10 Dec 2026 (a technical
    decision, no owner decision covers it): the position and the department follow the employee up to the approval and
    are frozen by it, because the approval is the moment of payment and the sheet is the record of it.

    Called from `approve_payroll_run` only. An approved run is never touched again.
    """
    from app.models import Department

    # Read the items back: the approval refreshes entries before this runs, and a row handed in earlier may no longer be
    # the row the run holds.
    db.flush()
    changed = []
    for item in db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).all():
        employee = db.get(Employee, item.employee_id)
        if employee is None:
            continue
        department = db.get(Department, employee.department_id) if employee.department_id else None
        wanted = {
            "position_snapshot": employee.position or "",
            "position_en_snapshot": employee.position_en,
            "position_zh_snapshot": employee.position_zh,
            "department_name_snapshot": getattr(department, "name", None) or "",
            "department_name_en_snapshot": getattr(department, "name_en", None),
            "department_name_zh_snapshot": getattr(department, "name_zh", None),
        }
        moved = {field: (getattr(item, field, None), value) for field, value in wanted.items()
                 if getattr(item, field, None) != value}
        if not moved:
            continue
        for field, (_old, value) in moved.items():
            setattr(item, field, value)
        db.add(AuditLog(
            actor=actor, action="payroll_item_identity_refreshed", entity_type="payroll_item",
            entity_id=str(item.id),
            old_value="; ".join(f"{field}={old}" for field, (old, _new) in moved.items()),
            new_value="; ".join(f"{field}={new}" for field, (_old, new) in moved.items()),
            reason="Position and department follow the employee up to approval, which freezes them (10 Dec 2026).",
        ))
        changed.append(item.employee_code_snapshot)
    return changed


class PayrollCreateError(ValueError):
    """A month that cannot be created, carrying the code the payroll page branches on.

    The route used to read these sentences in English and guess the code from their words, so a refusal that spoke a
    different sentence landed on another branch: a figure above the money column ceiling reached the cashier as
    «يجب اعتماد الحضور للشهر نفسه» and sent them to the wrong place entirely (review, 11 Dec 2026). The code is the
    exception's now, and the English sentence is only for the log.
    """

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class NoEmployeeInServiceError(ValueError):
    """A payroll run for a month with nobody in service: refused before anything is written."""

    code = "create_no_employees"


class PayrollRunCancelRefused(ValueError):
    """A draft run that carries payments cannot be cancelled; the refusal names the step that exists."""


def cancel_payroll_run(db: Session, run: PayrollRun, actor: str, *, reason: str) -> None:
    """Cancel a draft run so the month is free again, with a written reason in the audit trail.

    Nothing is deleted: the run keeps its rows and its status says what happened. A run that carries payments cannot be
    cancelled, because the money would then belong to a month that no longer exists - that refusal names the payment
    correction the app already has. Only a draft can be cancelled: a reopened run's payments sit in the closed run it
    came from, and cancelling it would strand them.
    """
    reason = (reason or "").strip()
    if not reason:
        raise PayrollRunCancelRefused("A written reason is required to cancel a payroll run.")
    if run.status != "draft":
        raise PayrollRunCancelRefused(
            "Only a draft payroll run can be cancelled; this run is %s." % run.status
        )
    payments = db.scalar(
        select(func.count()).select_from(PayrollPayment).join(
            PayrollItem, PayrollItem.id == PayrollPayment.payroll_item_id
        ).where(PayrollItem.payroll_run_id == run.id)
    )
    if payments:
        # The real exit, named: the payment is corrected on the item's payments panel, and once no payment is left the
        # run can be cancelled. Saying "cancel it later" without that step is what left HR with no way out.
        raise PayrollRunCancelRefused(
            "This run carries %d recorded payment(s). Correct or remove each payment on the employee's payments "
            "panel first, then cancel the run." % payments
        )
    old = run.status
    run.status = "cancelled"
    _audit(
        db, actor=actor, action="payroll_run_cancelled", entity_type="payroll_run",
        entity_id=str(run.id), old_value=old, new_value="cancelled", reason=reason,
    )
    # The month is gone, so the excess it carried is no longer owed: release it here, not by hand, or the later month
    # keeps deducting money for a month that no longer exists (10 Dec 2026).
    from app.payroll_carry_in import release_for_cancelled_run
    release_for_cancelled_run(db, run, actor, reason)


def approve_payroll_run(db: Session, run: PayrollRun, actor: str, today: date | None = None, *,
                        reason: str | None = None) -> None:
    if run.status not in {"draft", "reopened"}:
        raise ValueError("Only a draft or reopened payroll run can be approved.")
    today = today or _approval_today()
    if today <= run.period_end:
        raise PayrollMonthNotEndedError(
            "Payroll cannot be approved before the month has ended. Approval opens on the 1st of the next month."
        )
    attendance_month = db.scalar(
        select(AttendanceMonth).where(
            AttendanceMonth.period_start == run.period_start,
            AttendanceMonth.period_end == run.period_end,
        )
    )
    if attendance_month is None or attendance_month.status != "approved":
        raise ValueError("Attendance approval is required before payroll approval.")
    from app.department_file_requirement import require_department_files
    require_department_files(db, run.period_start, run.period_end)
    items = db.scalars(
        select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)
    ).all()
    if not items:
        raise ValueError("A payroll run without employee items cannot be approved.")
    run.overtime_daily_required = _daily_overtime_evidence(db, items)
    # The monthly overtime rule is checked on the figures themselves (question 14, 8 Dec 2026): the flag above only
    # says whether a day-by-day ledger exists, and on a reopened month it is False even for a monthly line that grew.
    from app.overtime_day_award import check_monthly_overtime, record_monthly_overtime_snapshot
    check_monthly_overtime(db, run, items, actor=actor, reason=reason)
    # Decision 11 compares against the figures the reviewer actually saw, recorded when they were saved for the screen.
    # Taking the snapshot here instead was wrong in both directions: after the linking below it already carried the late
    # reward (reviewer3 M4 on 438ce82), and before it the linking's own recompute read as a change (CI 47952364360).
    snapshot = reviewed_snapshot(db, run)
    # Compared item by item: one item with no review row used to drop the comparison
    # for the whole run, so a late item could carry every other item past a comparison nobody made. A missing record
    # now refuses the approval and names the item.
    missing = sorted(item.employee_code_snapshot for item in items if item.id not in snapshot)
    if missing:
        raise PayrollReviewRecordMissingError(missing)
    # The stored figures moved since the screen was recorded, and no linking is involved yet: something changed
    # the run outside the screen the reviewer looked at, so the approval refuses on exactly the figures that moved.
    drifted = sorted(
        item.employee_code_snapshot for item in items if _item_figures(item) != snapshot[item.id][0]
    )
    if drifted:
        raise PayrollFiguresChangedError(drifted)
    before = {item.id: snapshot[item.id][0] for item in items}
    linked: list = []
    refresh_draft_run_entries(db, run, actor, linked_out=linked)
    move_left_out_entries_to_next_month(db, run, actor)
    conflicted = []
    for item in items:
        conflicts = absence_leave_conflicts(db, item, run)
        if not conflicts:
            continue
        if not item.absence_leave_reviewed:
            conflicted.append(item.employee_code_snapshot)
            continue
        if item.absence_leave_review_fingerprint != _absence_leave_fingerprint(item, run, conflicts, db):
            conflicted.append(item.employee_code_snapshot)
    if conflicted:
        raise AbsenceLeaveConflictError(sorted(conflicted))
    changed = refresh_payroll_figures(db, run, items, before=before)
    if changed:
        # Decision 11 refuses a change the reviewer never saw. An entry approved after the screen was recorded is that
        # change. An entry that was already approved when the screen was recorded is not: the reviewer looked at
        # figures that had not been linked yet, and the approval brings them into the draft, which is Mo's decision of
        # 28 Nov 2026 10:46:41. Only the first kind refuses.
        marks = {"sa": 0, "ai": 0}
        for _figures, keys in snapshot.values():
            for kind, value in _seen_marks(keys).items():
                marks[kind] = max(marks.get(kind, 0), int(value))
        by_code = {item.employee_code_snapshot: item.employee_id for item in items}
        fresh = []
        for code in changed:
            employee_id = by_code.get(code)
            entries = [key for employee, key in linked if employee == employee_id]
            # No entry explains the change at all, or an entry created after the screen was recorded does: both are
            # changes the reviewer never saw.
            if not entries or any(int(key.split(":")[1]) > marks.get(key.split(":")[0], 0) for key in entries):
                fresh.append(code)
        if fresh:
            raise PayrollFiguresChangedError(fresh)
        # Every change came from entries the reviewer's screen already had, so the figures the approval brings in are
        # the figures it records.
        capture_reviewed_figures(db, run, actor)
    # The sheet is frozen at the approval, so it must describe the employee as they are at that moment (
    # 10 Dec 2026). Runs after the reviewed-figures comparison, which measures money only, so a title change neither
    # trips it nor hides a figure change.
    refresh_identity_snapshots(db, run, actor=actor)
    old = run.status
    run.status = "approved"
    run.approved_by = actor
    run.approved_at = utcnow()
    # What this approval accepts, so a later reopen can tell an unchanged monthly figure from a new one.
    record_monthly_overtime_snapshot(db, run, items, actor)
    _audit(
        db, actor=actor, action="payroll_run_approved", entity_type="payroll_run",
        entity_id=str(run.id), old_value=old, new_value="approved",
        reason="HR administrator approved payroll after review."
        + (" Late approval: after the planned pay date." if today > run.pay_date else ""),
    )


def close_payroll_run(db: Session, run: PayrollRun, actor: str, *, reason: str | None = None) -> None:
    if run.status != "approved":
        raise ValueError("Only approved payroll can be closed.")
    items = db.scalars(
        select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)
    ).all()
    # Closing is the last door before payment, so the monthly rule is checked here too, never by the daily flag alone.
    from app.overtime_day_award import check_monthly_overtime, record_monthly_overtime_snapshot
    check_monthly_overtime(db, run, items, actor=actor, reason=reason)
    record_monthly_overtime_snapshot(db, run, items, actor)
    for item in items:
        from app.overtime_day_award import item_has_payment
        if item_has_payment(db,item.id):continue # Existing paid snapshot remains frozen.
        if run.overtime_daily_required or item.overtime_daily_digest is not None:
            from app.overtime_day_award import verify_monthly_snapshot
            verify_monthly_snapshot(db,item)
    employee_ids = {item.employee_id for item in items}
    now = utcnow()
    leavers = _leaver_ids_in_run(db, run, employee_ids)
    run_installments = db.scalars(
        select(AdvanceInstallment)
        .join(AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id)
        .where(
            AdvanceInstallment.payroll_month == run.period_start,
            AdvanceInstallment.status == "scheduled",
            AdvanceInstallment.applied_payroll_run_id.is_(None),
            AdvanceRequest.status == "paid",
            AdvanceRequest.employee_id.in_(employee_ids or {-1}),
        )
        .with_for_update()
    ).all()
    run_installments = list(run_installments) + [i for i, _a in _leaver_later_installments(db, run, employee_ids, lock=True)]

    # Payroll items are the approved snapshot. A late payment/status change after draft creation must never silently
    # alter the amount consumed at close: an installment the item holds is consumed here, and an installment that
    # arrived after the approval is carried to the next month instead. A carry never stops the lock, because the
    # owner's rule for the month's entries is the rule for an installment too (payroll rules:16 — item 6 carry, on the snapshot item 7 keeps (an approved sheet is never reopened)).
    item_by_employee = {item.employee_id: item for item in items}
    month_rows = [row for row in run_installments if row.payroll_month == run.period_start]
    later_rows = [row for row in run_installments if row.payroll_month != run.period_start]  # a leaver's own months
    rows_by_employee: dict[int, list] = {}
    for row in month_rows:
        advance = db.get(AdvanceRequest, row.advance_request_id)
        if advance is not None:
            rows_by_employee.setdefault(advance.employee_id, []).append(row)
    to_apply = list(later_rows)
    to_carry = []
    differences: list[tuple[PayrollItem, Decimal]] = []
    for employee_id, rows in rows_by_employee.items():
        item = item_by_employee.get(employee_id)
        held = money(Decimal(item.advance_deduction)) if item is not None else money(Decimal("0.00"))
        scheduled = money(sum((Decimal(row.amount) for row in rows), Decimal("0.00")))
        if item is None or held <= 0:
            # None of this advance is in the approved snapshot, so the installment arrived after the approval and
            # moves to its own month whole (payroll rules:16 — item 6, the remainder carries to the next month with a visible note).
            to_carry.extend(rows)
            continue
        to_apply.extend(rows)
        if held != scheduled:
            # The installment changed after the approval. The item still holds what it holds, and the difference is
            # carried as money rather than left in the audit log (payroll rules:16 — item 6, the remainder carries to the next month with a visible note).
            differences.append((item, money(held - scheduled), rows))
    if to_carry:
        carried = _move_installments_forward(
            db, run, to_carry, actor,
            "The installment was placed after the payroll was approved and the item does not hold it")
        if carried != len(to_carry):
            # The only refusal left: the carry itself could not be recorded, because the next month already has an
            # applied installment for the same advance. That is a real inconsistency, not a carry.
            raise AdvanceDeductionsChangedError(
                "Advance installment not settled: "
                + ", ".join(f"#{row.id} ({row.amount})" for row in to_carry)
                + " could not be carried to the next month because an installment of the same advance is already "
                  "applied there; reopen/recreate payroll before closing."
            )
    for installment in to_apply:
        installment.status = "applied"
        installment.applied_payroll_run_id = run.id
        installment.applied_at = now
        installment.reversal_reference = None
    # The installment status changes above are still pending on a session with autoflush off, and the carry reads the
    # balance of every advance it touches.
    # Do not remove: `_move_installments_forward` runs twice in one close (the approved-snapshot pass and this one),
    # and this flush is what stops the second pass from seeing a stale status and carrying the same installment
    # twice or dropping it. Either way money is repeated or lost (review of D10, 9 Dec 2026).
    db.flush()
    for item, difference, rows in differences:
        _carry_advance_difference(db, run, item, difference, actor, rows)

    # Some test/runtime sessions intentionally disable autoflush. Flush the
    # installment status changes before counting remaining scheduled rows so
    # a single-installment advance can transition from paid to deducted.
    # Also load-bearing for the carry: this count decides whether an advance reads as fully deducted, and a stale
    # count either leaves an advance open that is paid or closes one that is not (review of D10, 9 Dec 2026).
    db.flush()

    advance_ids = {row.advance_request_id for row in to_apply}
    for advance in db.scalars(
        select(AdvanceRequest).where(AdvanceRequest.id.in_(advance_ids or {-1}))
    ).all():
        remaining = db.scalar(
            select(func.count(AdvanceInstallment.id)).where(
                AdvanceInstallment.advance_request_id == advance.id,
                AdvanceInstallment.status == "scheduled",
            )
        ) or 0
        if remaining == 0:
            advance.status = "deducted"
            advance.deducted_at = now
            advance.payroll_run_id = run.id
    # An entry approved after payroll approval is not in the approved snapshot, and the month is about to lock.
    # It moves to the next month with its original month as a label, exactly as an entry whose employee has no item
    # in the run does, so an approved entry is never refused or lost (Mo, 27 Nov 2026 23:41:38; Muse's review of
    # 5 Dec 2026 found the approval-to-close window was the one gap left).
    move_left_out_entries_to_next_month(db, run, actor)
    # An entry counts as applied only when the item's figures absorbed its amount. A paid item that could not take the
    # entry keeps it unapplied and named, so the record never says an amount was deducted when it was not. The budget
    # is the reward and sanction figure the item actually holds.
    pending_actions = db.scalars(
        select(StaffAction).where(
            StaffAction.employee_id.in_(employee_ids or {-1}),
            StaffAction.payroll_month == run.period_start,
            StaffAction.status == "approved",
            StaffAction.is_financial.is_(True),
            StaffAction.payroll_run_id == run.id,
            StaffAction.payroll_applied_at.is_(None),
        ).order_by(StaffAction.id)
    ).all()
    budget_by_employee: dict[int, dict[str, Decimal]] = {}
    for action in pending_actions:
        item = item_by_employee.get(action.employee_id)
        if item is None:
            continue
        budget = budget_by_employee.setdefault(action.employee_id, {
            "reward": money(Decimal(item.staff_reward_amount or 0)),
            # The sanction figure holds the month's whole charge; only the part the payment actually took can settle
            # an entry, so the carried part is not spent twice (Mo, 8 Dec 2026 — no message id).
            "sanction": money(max(Decimal("0.00"),
                                  Decimal(item.staff_sanction_amount or 0) - Decimal(item.carried_out_amount or 0))),
        })
        side = "reward" if action.kind == "reward" else "sanction"
        amount = money(Decimal(action.amount or 0))
        if budget[side] >= amount:
            budget[side] = money(budget[side] - amount)
            action.payroll_applied_at = now
            continue
        _audit(
            db, actor=actor, action="payroll_entry_not_applied", entity_type="payroll_item",
            entity_id=str(item.id), old_value=str(amount), new_value=str(budget[side]),
            reason=(f"{item.employee_code_snapshot}: entry #{action.id} ({action.kind} {amount}) was not deducted; "
                    f"the item holds only {budget[side]} of that side after the recorded payment. The entry stays "
                    f"unapplied and needs a settlement or an explicit carry."),
        )
        if action.employee_id in leavers:
            # An employee with no future has no next month to collect the entry (Mo, 9 Dec 2026 — no message
            # id): the shortfall becomes his debt, and create_debts_for_closed_run marks this entry settled by that
            # debt.
            _audit(
                db, actor=actor, action="payroll_entry_waits_for_debt", entity_type="staff_action",
                entity_id=str(action.id), old_value=str(amount), new_value=str(budget[side]),
                reason=(f"{item.employee_code_snapshot}: entry #{action.id} ({action.kind} {amount}) was not "
                        f"deducted and the employee has no later month, so it is settled by the debt recorded at "
                        f"this close instead of moving forward."),
            )
            continue
        _move_unapplied_entry_to_next_month(db, run, action, item, actor)
    run.status = "closed"
    run.closed_by = actor
    run.closed_at = now
    from app.employee_debts import create_debts_for_closed_run
    create_debts_for_closed_run(db, run, items, leavers, actor)
    _record_carried_sanction_collection(db, run, items, actor, now)
    _audit(
        db, actor=actor, action="payroll_run_closed", entity_type="payroll_run",
        entity_id=str(run.id), old_value="approved", new_value="closed",
        reason="Payroll period closed after approval.",
    )


def _release_advance_installments_for_run(db: Session, run: PayrollRun, actor: str) -> None:
    """Give the run's installments back to the schedule when the run is reopened.

    A reopened run has to be able to collect the same installment again when it closes, so the row goes back to
    `scheduled` with its applied fields cleared and the reopen recorded in its reference. `reversed` means one thing
    only now: the money was actually returned or the installment was cancelled, and a reversed installment is never
    due again. Mixing the two meanings would leave an advance that is never collected.
    """
    applied = db.scalars(
        select(AdvanceInstallment)
        .where(AdvanceInstallment.applied_payroll_run_id == run.id, AdvanceInstallment.status == "applied")
        .with_for_update()
    ).all()
    for installment in applied:
        installment.status = "scheduled"
        installment.reversal_reference = f"payroll-run:{run.id}:reopened-by:{actor}"
        installment.reversed_at = None
        installment.applied_payroll_run_id = None
        installment.applied_at = None
    for advance_id in {item.advance_request_id for item in applied}:
        advance = db.get(AdvanceRequest, advance_id)
        if advance is not None and advance.status == "deducted":
            advance.status = "paid"
            advance.deducted_at = None
            advance.payroll_run_id = None


def decide_deduction_line(db: Session, item: PayrollItem, *, kind: str, approve: bool,
                          reason: str | None, actor: str) -> None:
    """HR approves or cancels one deduction line of a payroll item (leave-attendance rules:90 — approve or cancel every deduction, 4 Dec 2026 01:17:14, mockup 1).

    Approve records the decision and leaves the figure exactly as the engine computed it: it never moves money
    by itself, and the pin still comes only from typing a different number. Cancel keeps the amount on the item
    for the record and takes it out of the deduction total and the net, and needs a reason. Both write an audit
    row with the user and the time. Reopening the run clears every decision, like a typed figure.
    """
    run = db.get(PayrollRun, item.payroll_run_id)
    if run is None or run.status not in {"draft", "reopened"}:
        raise ValueError("Payroll items can be edited only while the run is draft or reopened.")
    paid_total = db.scalar(
        select(func.coalesce(func.sum(PayrollPayment.amount), 0)).where(
            PayrollPayment.payroll_item_id == item.id
        )
    )
    if Decimal(str(paid_total or 0)) > 0:
        raise ValueError("A payroll item with recorded payments cannot be edited; record an adjustment separately.")
    if kind not in DEDUCTION_LINES:
        raise ValueError("Field deduction_decisions cannot be edited.")
    clean_reason = (reason or "").strip()
    if not approve and not clean_reason:
        raise ValueError("A reason is required to cancel a deduction.")
    saved = deduction_decisions(item)
    previous_status = (saved.get(kind) or {}).get("status")
    old = json.dumps(saved, sort_keys=True, separators=(",", ":")) if saved else None
    saved[kind] = {"status": "approved" if approve else "cancelled",
                   "reason": clean_reason or None, "by": actor, "at": utcnow().isoformat(),
                   "amount": str(Decimal(getattr(item, DEDUCTION_LINES[kind]) or 0))}
    item.deduction_decisions = json.dumps(saved, sort_keys=True, separators=(",", ":"))
    _audit(db, actor=actor,
           action="payroll_deduction_approved" if approve else "payroll_deduction_cancelled",
           entity_type="payroll_item", entity_id=str(item.id), old_value=old,
           new_value=item.deduction_decisions, reason=clean_reason or None)
    if not approve or previous_status == "cancelled":
        # Cancel moves money, so the figures are re-run. Approving an undecided line records the decision and
        # leaves every figure exactly as the engine computed it: a first approve never changes money by itself.
        # Approving a line that was cancelled is HR undoing that cancel, and only the recompute puts the money
        # back where it was before the cancel, so the listed lines keep adding up to the net.
        recompute_payroll_item(item, run)
    _record_decision_amounts(db, item, actor)
    db.flush()
    capture_reviewed_figures(db, db.get(PayrollRun, item.payroll_run_id))


# NO WAY IN FROM THE APP (decisions notebook, 2026-11-28 17:40 - the entry that records the owner's «شيله» at 17:32:23,
# wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTU1RjA2QjFGMDBFQTAzMUQ0Q0IxNkNEMTgzNzM5MkUA, answering a question about the
# button): the reopen button and its route were removed. This function stayed in the tree because the test suite uses it
# to put a run into the reopened state (tests/test_g4_payroll_lifecycle_characterization.py and the payroll flow tests),
# so it is a state builder for tests, not a feature with a missing screen. Nothing in app/ calls it: no route, no screen,
# no assistant action. Whether a closed or approved run must also stay closed in the code is still open with the owner
# what is recorded is the button's removal, not this function's fate. Removing it would delete that
# state from the tests too, which is his call and not a cleanup - so it is marked here instead of being moved away or
# silently deleted.
def reopen_payroll_run(db: Session, run: PayrollRun, actor: str, reason: str) -> None:
    """Reopen a closed run. Unwired on purpose (see the comment above): tests call it, nothing in the app does."""
    if run.status != "closed":
        raise ValueError("Only a closed payroll run can be reopened.")
    if not reason.strip():
        raise ValueError("A reason is required to reopen payroll.")
    # Defense in depth: approve_payroll_run also refuses a changed carry once a later month exists.
    items = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).all()
    for it in items:
        if Decimal(it.carried_out_amount or 0) > 0 and _later_item(db, it, run) is not None:
            raise ValueError(
                "This month carries deductions into a later month that already exists; it cannot be reopened."
            )
    from app.employee_debts import drop_debts_for_reopened_run
    drop_debts_for_reopened_run(db, run.id, actor)
    _release_advance_installments_for_run(db, run, actor)
    # Last, after every step that can still refuse: reopening is the start-over action, so a figure HR typed
    # by hand is cleared and the lateness rules own the item again. A mistyped number must not be a trap, and
    # a refused reopen - a later month, a debt with a payment - must leave every pin exactly as it was.
    for it in items:
        it.lateness_manual = False
        # One audit row per cleared decision, so reopening leaves the same record a typed figure does.
        for kind, decision in deduction_decisions(it).items():
            _audit(db, actor=actor, action="payroll_deduction_decision_cleared",
                   entity_type="payroll_item", entity_id=str(it.id),
                   old_value=json.dumps({kind: decision}, sort_keys=True, separators=(",", ":")),
                   new_value=None, reason=reason)
        it.deduction_decisions = None
    from app.overtime_day_award import previous_monthly_overtime_hours, record_monthly_overtime_snapshot
    if not previous_monthly_overtime_hours(db, run):
        # A month approved or closed before the monthly snapshot existed has no baseline, so a reopen treated every
        # figure as new and demanded a reason for a figure the month had already accepted, which is the opposite of
        # decision 14 in the case it was written for. The figures the month holds now are the baseline, recorded as
        # recovered.
        record_monthly_overtime_snapshot(db, run, items, actor)
        _audit(db, actor=actor, action="payroll_monthly_overtime_baseline_recovered", entity_type="payroll_run",
               entity_id=str(run.id), old_value=None, new_value=str(len(items)),
               reason="Recovered the monthly overtime baseline from the figures this month was approved with.")
    run.status = "reopened"
    run.overtime_daily_required = _daily_overtime_evidence(db, items)
    run.reopened_by = actor
    run.reopened_at = utcnow()
    run.reopen_reason = reason.strip()
    if run.register_approved_at is not None or run.finance_ready_at is not None:
        # A reopened run needs a fresh notice and a fresh approval of the reprinted register.
        run.finance_ready_by = run.finance_ready_at = None
        run.register_approved_by = run.register_approved_at = None
    # The cleared pins must not leave stale figures behind. Recompute every item exactly as approve
    # does, so the reopened page and the database agree instead of contradicting each other until the
    # next approve (money review, 4 Dec 2026).
    _refresh_item_lateness(db, items, run)
    _refresh_item_absence_days(db, items, run)
    from app.overtime_day_award import item_has_payment

    for it in items:
        if item_has_payment(db, it.id):
            # A paid item's figures are frozen: reopening clears the pins but must
            # never move money that has already gone out.
            continue
        _sync_leave_cash_amount(db, it)
        recompute_payroll_item(it, run)
        _record_decision_amounts(db, it, "system")
    _audit(
        db, actor=actor, action="payroll_run_reopened", entity_type="payroll_run",
        entity_id=str(run.id), old_value="closed", new_value="reopened",
        reason=reason.strip(),
    )


def payment_totals(db: Session, item: PayrollItem) -> tuple[Decimal, Decimal, str]:
    paid = db.scalar(
        select(func.coalesce(func.sum(PayrollPayment.amount), 0)).where(
            PayrollPayment.payroll_item_id == item.id,
            PayrollPayment.superseded_by_payment_id.is_(None),
        )
    )
    paid_total = money(Decimal(str(paid or 0)))
    due = money(max(Decimal("0.00"), Decimal(item.net_pay) - paid_total))
    # Half a pound or less is settled by the printed net, not chased as a debt.
    if due <= PAYMENT_ROUNDING_TOLERANCE:
        due = Decimal("0.00")
    if paid_total <= 0:
        status = "unpaid"
    elif due > 0:
        status = "partially_paid"
    else:
        status = "fully_paid"
    return paid_total, due, status


def add_payroll_payment(
    db: Session,
    item: PayrollItem,
    *,
    amount: Decimal,
    paid_date: date,
    method: str,
    reference: str | None,
    actor: str,
) -> PayrollPayment:
    run = db.get(PayrollRun, item.payroll_run_id)
    if run is None or run.status != "closed":
        raise ValueError("Payments can be recorded only after payroll is closed.")
    if run.overtime_daily_required or item.overtime_daily_digest is not None:
        from app.overtime_day_award import verify_frozen_monthly_snapshot
        verify_frozen_monthly_snapshot(db,item)
    else:
        # A monthly-only line is checked on its own figure, not on the run's daily flag: the flag alone let a reopened
        # month pay a monthly number above the recorded attendance surplus.
        from app.overtime_day_award import check_monthly_overtime
        check_monthly_overtime(db, run, [item], actor=actor, context='pay')
    if method not in PAYMENT_METHODS:
        raise ValueError("Invalid payment method.")
    if paid_date > datetime.now(CAIRO_TZ).date():
        raise ValueError("Payment date cannot be in the future.")
    amount = Decimal(str(amount))
    # NaN and infinity are refused by name before any comparison: `amount <= 0` raises InvalidOperation on NaN, and
    # infinity passed it and then raised inside money() - a 500 the clerk could not act on.
    if not amount.is_finite() or amount > MONEY_COLUMN_CEILING:
        raise ValueError("Payment amount is outside the allowed range.")
    if amount <= 0:
        raise ValueError("Payment amount must be positive.")
    if money(amount) == 0:
        # An amount that rounds to nothing is not a payment: stored as 0.00 it broke the column's amount > 0 check
        # and surfaced as a database error instead of the whole-pound sentence the page shows.
        raise PayrollPaymentNotWholePoundsError(PAYMENT_NOT_WHOLE_POUNDS)
    if money(amount) != printed_pounds(money(amount)):
        # Every payroll figure is a whole pound, so a payment with piastres can never be reconciled with the payslip
        # or the register. The guard sits here, in the one function every caller goes through.
        raise PayrollPaymentNotWholePoundsError(PAYMENT_NOT_WHOLE_POUNDS)
    paid_total, due, _ = payment_totals(db, item)
    # The printed net is the amount due: when the stored remainder is a half pound or less, the payment may clear it
    # up to the printed figure, and the difference is recorded instead of blocking the payment for ever. Above that,
    # the guard is the plain remaining amount.
    remainder = money(max(Decimal("0.00"), Decimal(item.net_pay) - paid_total))
    # What is still owed, as the payslip prints it: whole pounds. The half pound a legacy stored net can carry is
    # inside the tolerance, so the printed figure is the ceiling and the difference is recorded below.
    allowed_max = money(max(Decimal("0.00"), printed_pounds(remainder)))
    if amount > allowed_max:
        raise ValueError(f"Payment exceeds the remaining amount of {allowed_max}.")
    payment = PayrollPayment(
        payroll_item_id=item.id,
        amount=money(amount),
        paid_at=datetime.combine(paid_date, time(12, 0), tzinfo=CAIRO_TZ),
        method=method,
        reference=(reference or "").strip() or None,
        created_by=actor,
    )
    db.add(payment)
    db.flush()
    # Both directions are recorded. The same settlement used to be audited when HR paid above the stored remainder and
    # silent when the closing payment left the tolerance behind, so a half pound could vanish with no row and no way to
    # account for it a year later.
    if amount > remainder:
        settled_difference = money(amount - remainder)
        direction = "above"
    elif (remainder > amount
            and money(paid_total + amount) >= money(Decimal(item.net_pay) - PAYMENT_ROUNDING_TOLERANCE)):
        settled_difference = money(remainder - amount)
        direction = "below"
    else:
        settled_difference = None
        direction = ""
    if settled_difference is not None:
        # The sign carries the direction, and the reason says it in words (Muse's review of d8f8ab6): paying 6,001
        # against a stored 6,000.50 and paying 6,000 both settle half a pound, so an
        # unsigned 0.50 under one shared reason recorded two opposite facts as the same row.
        signed_difference = settled_difference if direction == "above" else -settled_difference
        settled_words = "left unpaid" if direction == "below" else "paid above it"
        _audit(
            db, actor=actor, action="payroll_payment_rounding_settled", entity_type="payroll_payment",
            entity_id=str(payment.id), old_value=str(remainder), new_value=str(money(signed_difference)),
            reason=(f"printed net {printed_pounds(Decimal(item.net_pay))} settled a stored remainder of "
                    f"{remainder}: {settled_difference} {settled_words}"),
        )
    _audit(
        db, actor=actor, action="payroll_payment_recorded", entity_type="payroll_payment",
        entity_id=str(payment.id), old_value=str(paid_total),
        new_value=str(paid_total + amount), reason=reference or method,
    )
    return payment


def correct_payroll_payment(
    db: Session,
    payment: PayrollPayment,
    *,
    corrected_amount: Decimal,
    reason: str,
    actor: str,
) -> PayrollPayment:
    """Replace a mistaken payment record with a corrected one, atomically.

    Bookkeeping only: no money moves. The original entry is kept and marked
    superseded by the new correcting entry, which links back to it and carries
    the recorded reason. Never edits or deletes the original record.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A reason is required to correct a payment record.")
    if payment.superseded_by_payment_id is not None:
        raise ValueError("This payment record was already corrected; correct the latest active record instead.")
    corrected_amount = Decimal(str(corrected_amount))
    # Guard before any arithmetic: NaN/Infinity and values beyond the
    # Numeric(12, 2) column capacity raise InvalidOperation instead of a
    # clean validation error.
    if not corrected_amount.is_finite() or corrected_amount > Decimal("9999999999.99"):
        raise ValueError("Corrected amount is outside the allowed range.")
    if corrected_amount <= 0:
        raise ValueError("Corrected amount must be positive.")
    if money(corrected_amount) != printed_pounds(money(corrected_amount)):
        # A correction replaces a recorded payment, so it meets the same whole-pound rule as the payment itself:
        # a fractional correction puts the item back above its recomputed net and the printed payslip disagrees
        # with what was paid. Guarded here, the one path every correction
        # goes through, not in the route.
        raise PayrollPaymentNotWholePoundsError(PAYMENT_NOT_WHOLE_POUNDS)
    if money(corrected_amount) == money(Decimal(payment.amount)):
        raise ValueError("Corrected amount equals the recorded amount; nothing to correct.")
    item = db.get(PayrollItem, payment.payroll_item_id)
    if item is None:
        raise ValueError("Payroll item not found for this payment.")
    run = db.get(PayrollRun, item.payroll_run_id)
    if run is None or run.status != "closed":
        raise ValueError("Payments can be corrected only after payroll is closed.")
    paid_total, _, _ = payment_totals(db, item)
    new_total = money(paid_total - Decimal(payment.amount) + corrected_amount)
    if new_total > Decimal(item.net_pay):
        raise ValueError(
            f"Corrected amount exceeds the remaining amount of {money(Decimal(item.net_pay) - (paid_total - Decimal(payment.amount)))}."
        )
    correction = PayrollPayment(
        payroll_item_id=payment.payroll_item_id,
        amount=money(corrected_amount),
        paid_at=payment.paid_at,
        method=payment.method,
        reference=payment.reference,
        created_by=actor,
        correction_of_id=payment.id,
        correction_reason=reason,
    )
    db.add(correction)
    db.flush()
    payment.superseded_by_payment_id = correction.id
    db.flush()
    _audit(
        db, actor=actor, action="payroll_payment_corrected", entity_type="payroll_payment",
        entity_id=str(payment.id), old_value=str(payment.amount),
        new_value=f"{correction.id}:{correction.amount}",
        reason=reason,
    )
    return correction
