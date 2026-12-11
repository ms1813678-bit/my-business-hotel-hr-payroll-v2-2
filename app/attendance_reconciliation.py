"""Conservative attendance reconciliation proposals; never approves payroll data."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from app.shift_matching import match_shift_by_clock
from app.time_semantics import DST_WALL_FALLBACK_ISSUE, local_elapsed_minutes_detail

ODD_PUNCH_COUNT_ISSUE = "odd_fingerprint_punch_count"
SHORT_DAY_ISSUE = "short_day_over_two_hours"
SHORT_DAY_ALERT_MINUTES = 120

# Mo approved the program-vs-fingerprint clock tolerance on 6 Dec 2026 (batch 46): a clock-in or
# clock-out within one minute of the program time is the same event, not a disagreement. Anything further apart is
# still surfaced as a mismatch, exactly as before.
CLOCK_MATCH_TOLERANCE_SECONDS = 60


def clock_matches(program_clock: datetime, fingerprint_clock: datetime) -> bool:
    """True when the two recorded times are the same event within the approved tolerance."""
    return abs((program_clock - fingerprint_clock).total_seconds()) <= CLOCK_MATCH_TOLERANCE_SECONDS

def shift_window(work_date: date, pattern: dict) -> tuple[datetime, datetime]:
    start_time = pattern.get("start_time")
    end_time = pattern.get("end_time")
    if not isinstance(start_time, time) or not isinstance(end_time, time):
        raise ValueError("shift_pattern_requires_start_and_end_times")
    start = datetime.combine(work_date, start_time)
    end = datetime.combine(work_date, end_time)
    if end <= start:
        end += timedelta(days=1)
    return start, end


# the decision, 9 Dec 2026: a fingerprint more than twelve hours after a shift start belongs to the shift that
# started, with a two-hour margin. The crossing boundary after the start is therefore fourteen hours, not twelve: a
# punch up to fourteen hours after the start stays with that shift, and only beyond it moves to the next day.
# The before-the-start direction is untouched: the decision named the after-the-start case only.
CROSSING_AFTER_START_MINUTES = 12 * 60
CROSSING_MARGIN_MINUTES = 2 * 60


def work_date_for_punch(punch_at: datetime, shift_start: time) -> date:
    """Assign a midnight-crossing punch to the date on which its shift started."""
    observed = punch_at.time()
    if observed < shift_start and (shift_start.hour * 60 + shift_start.minute
                                   - observed.hour * 60 - observed.minute) > 12 * 60:
        return punch_at.date() - timedelta(days=1)
    if observed > shift_start and (observed.hour * 60 + observed.minute
                                   - shift_start.hour * 60 - shift_start.minute
                                   ) > CROSSING_AFTER_START_MINUTES + CROSSING_MARGIN_MINUTES:
        return punch_at.date() + timedelta(days=1)
    return punch_at.date()


def infer_non_security_shift(first_clock_in: datetime, patterns: list[dict]) -> dict:
    """Use only the first observed clock-in and configured department patterns."""
    matched = match_shift_by_clock(first_clock_in, patterns)
    if matched["status"] != "matched":
        return {
            "status": "needs_review",
            "shift": None,
            "work_date": None,
            "reason": matched["reason"],
        }
    pattern = matched["shift"]
    return {
        "status": "ready_for_review",
        "shift": pattern,
        "work_date": work_date_for_punch(first_clock_in, pattern["start_time"]),
        "reason": None,
    }


def reconcile_attendance_day(
    *,
    work_date: date,
    shift_pattern: dict,
    program_clock_in: datetime | None,
    program_clock_out: datetime | None,
    fingerprint_punches: list[datetime],
) -> dict:
    """Prepare a daily comparison, preserving both sources and surfacing differences.

    The program report is primary. Fingerprint evidence fills missing endpoints only.
    A disagreement is not silently resolved; HR receives both values for review.
    """
    scheduled_start, scheduled_end = shift_window(work_date, shift_pattern)
    evidence_start = scheduled_start - timedelta(minutes=120)
    evidence_end = scheduled_end + timedelta(minutes=120)
    relevant = sorted(
        punch for punch in fingerprint_punches
        if evidence_start <= punch <= evidence_end
    )
    first_fingerprint = relevant[0] if relevant else None
    last_fingerprint = relevant[-1] if len(relevant) >= 2 else None

    selected_in = program_clock_in or first_fingerprint
    selected_out = program_clock_out or last_fingerprint
    issues = []
    if len(relevant) != len(set(relevant)):
        issues.append("duplicate_fingerprint_events")
    if len(relevant) == 1 and (program_clock_in is None or program_clock_out is None):
        issues.append("only_one_fingerprint_event")
    if not relevant and (program_clock_in is None or program_clock_out is None):
        issues.append("missing_fingerprint_evidence")
    distinct_punches = len(set(relevant))   # an exact duplicate is device noise: it has its own alert and is not counted
    if distinct_punches >= 3 and distinct_punches % 2 == 1:   # a lone punch already has only_one_fingerprint_event
        issues.append(ODD_PUNCH_COUNT_ISSUE)   # Mo, 29 Nov 2026 9:12:43 (answer 3): alert only, no calculation change
    if program_clock_in and first_fingerprint and not clock_matches(program_clock_in, first_fingerprint):
        issues.append("program_fingerprint_clock_in_mismatch")
    if program_clock_out and last_fingerprint and not clock_matches(program_clock_out, last_fingerprint):
        issues.append("program_fingerprint_clock_out_mismatch")

    if selected_out is not None and selected_in is not None and selected_out <= selected_in:
        if scheduled_end.date() > scheduled_start.date() and selected_out.date() == work_date:
            selected_out = selected_out + timedelta(days=1)
        elif program_clock_in is None and last_fingerprint is None:
            # The program file has no clock-in and the fingerprint has a single punch: the "in" is that lone punch, which sits at or after the out.
            # Saying the out is not after the in would blame a clock-in nobody recorded: the endpoints are incomplete.
            issues.append("incomplete_attendance_endpoints")
            selected_in = None
        else:
            issues.append("clock_out_not_after_clock_in")

    worked_minutes = None
    if selected_in is not None and selected_out is not None and selected_out > selected_in:
        worked_minutes, basis = local_elapsed_minutes_detail(selected_in, selected_out)
        if basis == "wall_fallback":
            issues.append(DST_WALL_FALLBACK_ISSUE)
        if int((scheduled_end - scheduled_start).total_seconds() // 60) - worked_minutes > SHORT_DAY_ALERT_MINUTES:
            issues.append(SHORT_DAY_ISSUE)
    else:
        issues.append("incomplete_attendance_endpoints")

    return {
        "work_date": work_date,
        "shift_pattern_id": shift_pattern.get("id"),
        "scheduled_start_at": scheduled_start,
        "scheduled_end_at": scheduled_end,
        "program_clock_in": program_clock_in,
        "program_clock_out": program_clock_out,
        "first_clock_in": first_fingerprint,
        "last_clock_out": last_fingerprint,
        "selected_clock_in": selected_in,
        "selected_clock_out": selected_out,
        "worked_minutes": worked_minutes,
        "issues": sorted(set(issues)),
        "status": "ready_for_review" if not issues else "needs_review",
    }


def resolve_security_shift(employee_id: int, work_date: date, assignment: dict | None, patterns: list[dict]) -> dict:
    """Use the approved Security roster assignment; never infer Security from a punch."""
    if assignment is None:
        return {
            "status": "needs_review", "shift": None, "work_date": work_date,
            "reason": "security_roster_assignment_missing",
        }
    if assignment.get("employee_id") != employee_id or assignment.get("work_date") != work_date:
        return {
            "status": "needs_review", "shift": None, "work_date": work_date,
            "reason": "security_roster_assignment_identity_mismatch",
        }
    pattern_id = assignment.get("shift_pattern_id")
    matches = [item for item in patterns if item.get("id") == pattern_id]
    if len(matches) != 1:
        return {
            "status": "needs_review", "shift": None, "work_date": work_date,
            "reason": "security_roster_shift_pattern_missing_or_ambiguous",
        }
    return {
        "status": "ready_for_review",
        "shift": matches[0],
        "work_date": work_date,
        "reason": None,
    }


def _scheduled_shift(schedule_day) -> bool:
    """True when the schedule names a shift for this day: not OFF, not a leave, and a start time."""
    return bool(schedule_day.shift_start is not None
                and not getattr(schedule_day, "is_off", False)
                and not getattr(schedule_day, "leave_code", None))


def _end_from_daily_hours(start: time, daily_hours) -> time | None:
    """The shift's end when the schedule gives the start and the employee's contract gives the length.

    The end lands on the whole hour, because a shift that ends at a made-up minute would be invented: a night shift
    that starts at 20:00 with eight contract hours ends at 04:00 (11 Dec 2026).
    """
    if daily_hours is None:
        return None
    minutes = int(Decimal(str(daily_hours)) * 60)
    if minutes <= 0:
        return None
    total = start.hour * 60 + start.minute + minutes
    if start.minute or minutes % 60:
        total = -(-total // 60) * 60
    total %= 24 * 60
    return time(hour=total // 60, minute=total % 60)


def _pattern_from_schedule(schedule_day, patterns: list[dict], daily_hours=None) -> dict | None:
    """The day's window from the schedule: its start, and the length of the shift that starts at that minute.

    The schedule cell carries a start time only. The end comes from the department pattern that starts at the same
    minute, and when no department pattern starts then, from the employee's contract hours - the start still comes
    from the schedule, so the punch never decides which shift the day was (Instinct, 10 Dec 2026; 11 Dec 2026).
    """
    start = schedule_day.shift_start
    same_start = next((pattern for pattern in patterns if pattern.get("start_time") == start), None)
    end = getattr(schedule_day, "shift_end", None) or (same_start or {}).get("end_time")
    if end is None:
        end = _end_from_daily_hours(start, daily_hours)
    if end is None:
        return None
    return {
        "id": (same_start or {}).get("id"),
        "name": (same_start or {}).get("name") or f"{start.strftime('%H:%M')}",
        "start_time": start,
        "end_time": end,
        "match_before_minutes": (same_start or {}).get("match_before_minutes"),
        "match_after_minutes": (same_start or {}).get("match_after_minutes"),
    }


def build_monthly_reconciliation_proposals(
    *,
    employees: list[dict],
    period_start: date,
    period_end: date,
    program_events: list[dict],
    fingerprint_events: list[dict],
    patterns_by_department: dict[int, list[dict]],
    security_assignments: list[dict],
    security_department_id: int,
    security_approved_dates: set[date],
    schedule_facts: dict | None = None,
) -> list[dict]:
    """Build one review proposal per employee/work date without approving any day."""
    if period_end < period_start:
        raise ValueError("attendance_period_is_invalid")

    program_by_day = {}
    for event in program_events:
        punch_at = event.get("punch_at")
        employee_id = event.get("employee_id")
        if not isinstance(punch_at, datetime) or employee_id is None:
            continue
        key = (employee_id, punch_at.date())
        program_by_day.setdefault(key, []).append(event)

    punches_by_employee = {}
    for event in fingerprint_events:
        punch_at = event.get("punch_at")
        employee_id = event.get("employee_id")
        if isinstance(punch_at, datetime) and employee_id is not None:
            punches_by_employee.setdefault(employee_id, []).append(punch_at)
    for punches in punches_by_employee.values():
        punches.sort()

    assignments = {
        (item["employee_id"], item["work_date"]): item
        for item in security_assignments
    }
    patterns_by_id = {
        pattern["id"]: pattern
        for patterns in patterns_by_department.values()
        for pattern in patterns
    }

    calendar_days = []
    current = period_start
    while current <= period_end:
        calendar_days.append(current)
        current += timedelta(days=1)

    # Group the program-report events by employee once; the employee-day loop below used to
    # rescan the whole list for every day.
    program_events_by_employee: dict[int, list[dict]] = {}
    for item in program_events:
        program_events_by_employee.setdefault(item.get("employee_id"), []).append(item)

    proposals = []
    for employee in employees:
        employee_id = employee["id"]
        department_id = employee["department_id"]
        department_by_date = employee.get("department_by_date", {})
        all_punches = punches_by_employee.get(employee_id, [])
        non_security_candidates = {}
        non_security_unmatched_dates = set()
        matched_shift_windows = []

        scheduled_from_schedule = False
        by_calendar_date = {}
        for punch in all_punches:
            by_calendar_date.setdefault(punch.date(), []).append(punch)
        for calendar_date, day_punches in by_calendar_date.items():
            day_department_id = department_by_date.get(calendar_date, department_id)
            if day_department_id == security_department_id:
                continue
            patterns = patterns_by_department.get(day_department_id, [])
            first_result = infer_non_security_shift(day_punches[0], patterns)
            # A previous overnight shift can end inside the next day's
            # configured start window (for example 23:00-07:00 followed
            # by a 07:00 shift). Its OUT must not be inferred as a new
            # day's IN merely because both windows contain that timestamp.
            previous_candidate = non_security_candidates.get(
                calendar_date - timedelta(days=1)
            )
            previous_shift = (
                previous_candidate.get("shift")
                if previous_candidate and not previous_candidate.get("conflict")
                else None
            )
            previous_overnight_window = None
            if previous_shift:
                previous_start, previous_end = shift_window(
                    calendar_date - timedelta(days=1), previous_shift
                )
                if previous_end.date() > previous_start.date():
                    previous_overnight_window = (
                        previous_start - timedelta(minutes=120),
                        previous_end + timedelta(minutes=120),
                    )
            first_punch_may_be_previous_out = bool(
                previous_overnight_window
                and previous_overnight_window[0] <= day_punches[0]
                <= previous_overnight_window[1]
            )
            if first_punch_may_be_previous_out:
                first_result = {
                    "status": "needs_review",
                    "shift": None,
                    "work_date": None,
                    "reason": "first_punch_may_belong_to_previous_overnight_shift",
                }
            if first_result["status"] != "ready_for_review":
                # If every event fits that already identified overnight
                # shift window, it belongs to the previous work date.
                belongs_to_previous_shift = bool(
                    previous_overnight_window
                    and all(
                        previous_overnight_window[0] <= punch <= previous_overnight_window[1]
                        for punch in day_punches
                    )
                )
                if not belongs_to_previous_shift:
                    non_security_unmatched_dates.add(calendar_date)
                continue
            work_date = first_result["work_date"]
            # Remember this matched shift's own evidence window (shift +/- 120 minutes). Only punches inside it
            # belong to that day's row; any other punch on the same calendar date stays visible for review.
            own_start, own_end = shift_window(work_date, first_result["shift"])
            matched_shift_windows.append((own_start - timedelta(minutes=120), own_end + timedelta(minutes=120)))
            if period_start <= work_date <= period_end:
                candidate = non_security_candidates.get(work_date)
                if candidate and candidate["shift"].get("id") != first_result["shift"].get("id"):
                    non_security_candidates[work_date] = {
                        "conflict": True, "shift": None,
                    }
                else:
                    non_security_candidates[work_date] = {
                        "conflict": False, "shift": first_result["shift"],
                    }

        for work_date in calendar_days:
            work_department_id = department_by_date.get(work_date, department_id)
            service_periods = employee.get("service_periods")
            if service_periods:
                in_service = any(
                    period["start_date"] <= work_date
                    and (period.get("end_date") is None or work_date <= period["end_date"])
                    for period in service_periods
                )
                if not in_service:
                    continue
            elif employee.get("hire_date") and work_date < employee["hire_date"]:
                continue
            calendar_program_day = program_by_day.get((employee_id, work_date), [])
            program_day = calendar_program_day
            program_ins = [
                item["punch_at"] for item in program_day
                if str(item.get("event_type", "")).casefold() in {"in", "clock in", "check in"}
            ]
            program_outs = [
                item["punch_at"] for item in program_day
                if str(item.get("event_type", "")).casefold() in {"out", "clock out", "check out"}
            ]
            program_in = min(program_ins) if program_ins else None
            program_out = max(program_outs) if program_outs else None

            security_assignment = None
            if work_department_id == security_department_id:
                security_assignment = assignments.get((employee_id, work_date))
                if security_assignment is None and work_date in security_approved_dates:
                    # An approved Security roster with no assignment means OFF for this employee.
                    continue
                pattern = patterns_by_id.get(
                    security_assignment.get("shift_pattern_id")
                ) if security_assignment else None
                if security_assignment and pattern is None:
                    proposal = {
                        "work_date": work_date, "shift_pattern_id": None,
                        "scheduled_start_at": None, "scheduled_end_at": None,
                        "program_clock_in": program_in, "program_clock_out": program_out,
                        "first_clock_in": None, "last_clock_out": None,
                        "worked_minutes": None, "issues": ["security_roster_shift_pattern_missing"],
                        "status": "needs_review",
                    }
                    proposals.append({
                        "employee_id": employee_id, "proposal": proposal,
                        "security_shift_assignment_id": security_assignment.get("id"),
                    })
                    continue
            else:
                candidate = non_security_candidates.get(work_date)
                if candidate and candidate.get("conflict"):
                    proposal = {
                        "work_date": work_date, "shift_pattern_id": None,
                        "scheduled_start_at": None, "scheduled_end_at": None,
                        "program_clock_in": program_in, "program_clock_out": program_out,
                        "first_clock_in": None, "last_clock_out": None,
                        "worked_minutes": None, "issues": ["conflicting_first_punch_shift_proposals"],
                        "status": "needs_review",
                    }
                    proposals.append({"employee_id": employee_id, "proposal": proposal})
                    continue
                pattern = candidate.get("shift") if candidate else None
                # The shift schedule is a source of its own: each cell carries the shift start, a leave name or OFF
                # (app/schedule_workbook.py, app/threeway_adapter_schedule.py). When it names a shift for this day that
                # is the window payroll measures, and the punch no longer decides which shift the employee worked
                # (Instinct, 10 Dec 2026). A day it calls OFF or leave, or has no cell for, is not scheduled.
                schedule_day = (schedule_facts or {}).get((employee_id, work_date))
                if schedule_day is not None and _scheduled_shift(schedule_day):
                    pattern = _pattern_from_schedule(schedule_day, patterns, employee.get("daily_hours"))
                    scheduled_from_schedule = pattern is not None

            if pattern is None:
                previous_candidate = non_security_candidates.get(work_date - timedelta(days=1))
                previous_shift = (
                    previous_candidate.get("shift")
                    if previous_candidate and not previous_candidate.get("conflict")
                    else None
                )
                previous_shift_punches = []
                if previous_shift:
                    previous_start, previous_end = shift_window(
                        work_date - timedelta(days=1), previous_shift
                    )
                    if previous_end.date() > previous_start.date():
                        previous_shift_punches = [
                            punch for punch in all_punches
                            if previous_start - timedelta(minutes=120)
                            <= punch <= previous_end + timedelta(minutes=120)
                        ]
                unassigned_fingerprint_punches = [
                    punch for punch in all_punches
                    if punch not in previous_shift_punches
                ]
                unmatched_fingerprint = (
                    work_department_id != security_department_id
                    and (
                        work_date in non_security_unmatched_dates
                        or work_date + timedelta(days=1) in non_security_unmatched_dates
                    )
                    and not previous_shift_punches
                )
                # A punch on this calendar day that no assigned schedule explains. Same calendar date
                # only: a punch after midnight is either the previous overnight shift's OUT (already
                # handled above) or the next day's own row, and counting it here would manufacture a
                # duplicate review row for the day before it.
                has_fingerprint_evidence = any(
                    punch.date() == work_date
                    for punch in unassigned_fingerprint_punches
                )
                # A missing row in both source files is not proof of an absence:
                # without an assigned schedule, do not manufacture a daily record.
                # A next-calendar-day OUT event may already belong to the
                # previous day's overnight shift. Do not create a duplicate
                # review row for that same event.
                previous_candidate = non_security_candidates.get(work_date - timedelta(days=1))
                previous_shift = (
                    previous_candidate.get("shift")
                    if previous_candidate and not previous_candidate.get("conflict")
                    else None
                )
                previous_day_events = []
                previous_shift_window = None
                if previous_shift:
                    previous_start, previous_end = shift_window(
                        work_date - timedelta(days=1), previous_shift
                    )
                    if previous_end.date() > previous_start.date():
                        previous_shift_window = (
                            previous_start - timedelta(minutes=120),
                            previous_end + timedelta(minutes=120),
                        )
                    previous_day_events = [
                        item for item in calendar_program_day
                        if previous_shift_window
                        and previous_shift_window[0]
                        <= item["punch_at"]
                        <= previous_shift_window[1]
                    ]
                unassigned_program_day = [
                    item for item in calendar_program_day
                    if item not in previous_day_events
                ]
                unassigned_fingerprint = [
                    punch for punch in all_punches
                    if work_date <= punch.date() <= work_date + timedelta(days=1)
                    # Punches inside the evidence window of a shift that was already matched belong to that
                    # day's own row, not to this one. A stray punch outside every matched window stays here.
                    and not any(low <= punch <= high for low, high in matched_shift_windows)
                    and not (
                        previous_shift_window
                        and previous_shift_window[0] <= punch <= previous_shift_window[1]
                    )
                ]
                missing_security_roster_day = (
                    work_department_id == security_department_id
                    and security_assignment is None
                    and work_date not in security_approved_dates
                )
                if (
                    not unassigned_program_day
                    and not unmatched_fingerprint
                    and not unassigned_fingerprint
                    and not missing_security_roster_day
                    # A day with a fingerprint punch and no assigned schedule is real evidence HR
                    # must see; it is not an empty day to skip. Never manufacture a record for a
                    # day with no punch at all.
                    and not has_fingerprint_evidence
                ):
                    continue
                program_day = unassigned_program_day
                program_ins = [
                    item["punch_at"] for item in program_day
                    if str(item.get("event_type", "")).casefold() in {"in", "clock in", "check in"}
                ]
                program_outs = [
                    item["punch_at"] for item in program_day
                    if str(item.get("event_type", "")).casefold() in {"out", "clock out", "check out"}
                ]
                program_in = min(program_ins) if program_ins else None
                program_out = max(program_outs) if program_outs else None
                issue = (
                    "security_roster_assignment_missing"
                    if work_department_id == security_department_id
                    else "fingerprint_shift_inference_missing"
                    if program_day
                    else "fingerprint_shift_unmatched_or_ambiguous"
                )
                # What the shift schedule said about this day, carried on the row: with no shift pattern, a day the
                # schedule calls OFF is a rest day with a punch - the ordinary case - and the review decisions must be
                # able to see that instead of being refused as "not a rest day" (11 Dec 2026). The schedule is the only
                # legitimate shift source, so its own answer travels with the row rather than being guessed later.
                schedule_day = (schedule_facts or {}).get((employee_id, work_date))
                schedule_cell = (
                    "OFF" if getattr(schedule_day, "is_off", False)
                    else (getattr(schedule_day, "leave_code", None) or None)
                )
                proposal = {
                    "work_date": work_date, "shift_pattern_id": None,
                    "scheduled_start_at": None, "scheduled_end_at": None,
                    "program_clock_in": program_in, "program_clock_out": program_out,
                    "first_clock_in": None, "last_clock_out": None,
                    "worked_minutes": None,
                    "issues": [issue],
                    "schedule_cell": schedule_cell,
                    "status": "needs_review",
                }
                proposals.append({"employee_id": employee_id, "proposal": proposal})
                continue

            scheduled_start, scheduled_end = shift_window(work_date, pattern)
            evidence_start = scheduled_start - timedelta(minutes=120)
            evidence_end = scheduled_end + timedelta(minutes=120)
            # Group program-report IN/OUT events by the scheduled shift window,
            # not by calendar date, so an overnight OUT remains on shift start day.
            program_day = [
                item for item in program_events_by_employee.get(employee_id, [])
                if item.get("employee_id") == employee_id
                and isinstance(item.get("punch_at"), datetime)
                and evidence_start <= item["punch_at"] <= evidence_end
                and (
                    scheduled_end.date() > scheduled_start.date()
                    or item["punch_at"].date() == work_date
                )
            ]
            program_ins = [
                item["punch_at"] for item in program_day
                if str(item.get("event_type", "")).casefold() in {"in", "clock in", "check in"}
            ]
            program_outs = [
                item["punch_at"] for item in program_day
                if str(item.get("event_type", "")).casefold() in {"out", "clock out", "check out"}
            ]
            program_in = min(program_ins) if program_ins else None
            program_out = max(program_outs) if program_outs else None
            day_fingerprint = [
                punch for punch in all_punches
                if evidence_start <= punch <= evidence_end
                and (
                    scheduled_end.date() > scheduled_start.date()
                    or punch.date() == work_date
                )
            ]
            proposal = reconcile_attendance_day(
                work_date=work_date,
                shift_pattern=pattern,
                program_clock_in=program_in,
                program_clock_out=program_out,
                fingerprint_punches=day_fingerprint,
            )
            # Multiple same-direction program events cannot be safely reduced
            # to min(IN)/max(OUT): preserve the proposal but require HR review.
            if len(program_ins) > 1:
                proposal["issues"] = sorted(set(proposal["issues"] + ["multiple_program_clock_in_events"]))
            if len(program_outs) > 1:
                proposal["issues"] = sorted(set(proposal["issues"] + ["multiple_program_clock_out_events"]))
            if len(set(item["punch_at"] for item in program_day)) != len(program_day):
                proposal["issues"] = sorted(set(proposal["issues"] + ["duplicate_program_events"]))
            if proposal["issues"]:
                proposal["status"] = "needs_review"
            # Where the window came from: a shift the schedule assigned, or one this punch suggested. Payroll
            # charges lateness only against the first (Instinct, 10 Dec 2026).
            proposal["schedule_source"] = (
                ("schedule" if (security_assignment or scheduled_from_schedule) else "inferred")
                if proposal.get("scheduled_start_at") else None
            )
            proposals.append({
                "employee_id": employee_id,
                "proposal": proposal,
                "security_shift_assignment_id": (
                    security_assignment.get("id") if security_assignment else None
                ),
            })
    return proposals
