"""Fingerprint adapter (U6): what the fingerprint batch says about each employee on each work date. Read-only, no wording.

It reads only the month's fingerprint batch punches (never a program report) and gives the work date through the existing
logic: attendance_reconciliation.build_monthly_reconciliation_proposals (shift windows, overnight keeps the start date, and a
punch on the 1st of the next month before the shift end stays with the previous month's last night shift). Nothing here
creates a shift, a record or a rule; a day with no matched shift keeps the calendar date of its punches.

Every employee in service on a day of the period gets one DayFacts, so punch_count == 0 means "the fingerprint has no punch".
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.attendance_reconciliation import build_monthly_reconciliation_proposals
from app.attendance_workflow import _department_history_by_date
from app.models import (AttendanceImportBatch, AttendancePunch, AuditLog, Department, Employee, EmployeeServicePeriod,
                        SecurityShiftAssignment, ShiftPattern)
from app.threeway_types import DayFacts

EVIDENCE_MARGIN = timedelta(minutes=120)   # the existing evidence window in attendance_reconciliation


def _batch(db, start: date, end: date):
    return db.scalars(
        select(AttendanceImportBatch).where(
            AttendanceImportBatch.source_type == "fingerprint",
            AttendanceImportBatch.period_start == start,
            AttendanceImportBatch.period_end.in_([end, end + timedelta(days=1)]),
            AttendanceImportBatch.status == "parsed",
        ).order_by(AttendanceImportBatch.id.desc()).limit(1)
    ).first()


def _in_service(employee, periods, day: date) -> bool:
    if periods:
        return any(p["start_date"] <= day and (p["end_date"] is None or day <= p["end_date"]) for p in periods)
    return not (employee.hire_date and day < employee.hire_date)


def facts_for_month(db, period_start: date, period_end: date) -> dict[tuple[int, date], DayFacts]:
    if period_end < period_start:
        raise ValueError("attendance_period_is_invalid")
    batch = _batch(db, period_start, period_end)
    if batch is None:
        return {}
    ref = f"fingerprint_batch:{batch.id}"

    punches_by_employee: dict[int, list[datetime]] = {}
    for punch in db.scalars(select(AttendancePunch).where(AttendancePunch.import_batch_id == batch.id)
                            .order_by(AttendancePunch.punch_at, AttendancePunch.id)):
        if punch.employee_id is not None and punch.punch_at is not None:
            punches_by_employee.setdefault(punch.employee_id, []).append(punch.punch_at)
    # An exact duplicate is device noise: it counts once.
    punches_by_employee = {k: sorted(set(v)) for k, v in punches_by_employee.items()}

    periods: dict[int, list[dict]] = {}
    for sp in db.scalars(select(EmployeeServicePeriod).order_by(EmployeeServicePeriod.employee_id,
                                                                EmployeeServicePeriod.start_date)):
        periods.setdefault(sp.employee_id, []).append({"start_date": sp.start_date, "end_date": sp.end_date})
    employees = [e for e in db.scalars(select(Employee).order_by(Employee.id))
                 if (any(p["start_date"] <= period_end and (p["end_date"] is None or p["end_date"] >= period_start)
                         for p in periods[e.id]) if periods.get(e.id) else e.status == "active")]
    if not employees:
        return {}
    history = _department_history_by_date(db, employees, period_start, period_end)

    security = db.scalar(select(Department).where(Department.name == "Security", Department.active.is_(True)))
    patterns: dict[int, list[dict]] = {}
    for p in db.scalars(select(ShiftPattern).where(ShiftPattern.active.is_(True))):
        patterns.setdefault(p.department_id, []).append({
            "id": p.id, "name": p.name, "start_time": p.start_time, "end_time": p.end_time,
            "match_before_minutes": p.match_before_minutes, "match_after_minutes": p.match_after_minutes})
    assignments = [{"id": a.id, "employee_id": a.employee_id, "work_date": a.work_date, "shift_pattern_id": a.shift_pattern_id}
                   for a in db.scalars(select(SecurityShiftAssignment).where(
                       SecurityShiftAssignment.work_date >= period_start, SecurityShiftAssignment.work_date <= period_end))]
    approved: set[date] = set()
    for raw in db.scalars(select(AuditLog.entity_id).where(AuditLog.action == "security_roster_day_approved",
                                                           AuditLog.entity_type == "security_roster")):
        try:
            d = date.fromisoformat(raw)
        except (TypeError, ValueError):
            continue
        if period_start <= d <= period_end:
            approved.add(d)

    proposals = build_monthly_reconciliation_proposals(
        employees=[{"id": e.id, "department_id": e.department_id, "hire_date": e.hire_date,
                    "service_periods": periods.get(e.id, []), "department_by_date": history[e.id]} for e in employees],
        period_start=period_start, period_end=period_end, program_events=[],
        fingerprint_events=[{"employee_id": e, "punch_at": p} for e, ps in punches_by_employee.items() for p in ps],
        patterns_by_department=patterns, security_assignments=assignments,
        security_department_id=security.id if security else -1, security_approved_dates=approved)
    proposed = {(item["employee_id"], item["proposal"]["work_date"]): item["proposal"] for item in proposals}

    # Punches already inside a matched shift's evidence window belong to that day, not to the calendar day they fall on.
    claimed_by_employee: dict[int, list[tuple[datetime, datetime]]] = {}
    for (emp_id, _), pr in proposed.items():
        if pr.get("scheduled_start_at"):
            claimed_by_employee.setdefault(emp_id, []).append(
                (pr["scheduled_start_at"] - EVIDENCE_MARGIN, pr["scheduled_end_at"] + EVIDENCE_MARGIN))
    # A punch on the 1st before the end of an overnight shift of the previous month's last night is not this month's.
    spill_until: dict[int, time] = {}
    for dept_id, plist in patterns.items():
        ends = [(datetime.combine(period_start, p["end_time"]) + EVIDENCE_MARGIN).time()
                for p in plist if p["end_time"] <= p["start_time"]]
        if ends:
            spill_until[dept_id] = max(ends)

    facts: dict[tuple[int, date], DayFacts] = {}
    for employee in employees:
        claimed = claimed_by_employee.get(employee.id, [])
        punches = punches_by_employee.get(employee.id, [])
        day = period_start
        while day <= period_end:
            if _in_service(employee, periods.get(employee.id), day):
                proposal = proposed.get((employee.id, day))
                if proposal and proposal.get("scheduled_start_at"):
                    start, end = proposal["scheduled_start_at"] - EVIDENCE_MARGIN, proposal["scheduled_end_at"] + EVIDENCE_MARGIN
                    overnight = proposal["scheduled_end_at"].date() > proposal["scheduled_start_at"].date()
                    mine = [p for p in punches if start <= p <= end and (overnight or p.date() == day)]
                else:
                    mine = [p for p in punches if p.date() == day and not any(a <= p <= b for a, b in claimed)
                            and not (day == period_start and p.time() <= spill_until.get(history[employee.id].get(day), time.min))]
                facts[(employee.id, day)] = DayFacts(
                    source="fingerprint", employee_id=employee.id, work_date=day, punch_count=len(mine),
                    clock_in=mine[0] if mine else None, clock_out=mine[-1] if len(mine) >= 2 else None, evidence_ref=ref)
            day += timedelta(days=1)
    return facts
