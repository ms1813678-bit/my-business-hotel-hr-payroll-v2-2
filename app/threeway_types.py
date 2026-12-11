"""Contracts for the three-source attendance work (U0). Every unit codes against this file; change it only through the integrator.

Mo, 4 Dec 2026 18:10 (wamid ...QTVDQ0IxQUUzNkM5Q0Q5MTQxNTg2OUVCMEU1RDNDMkMA): attendance and leave are decided from three
sources. Fingerprint is number one and primary. The shift schedule (leaves under one name, shift start times) is the second:
weekly Saturday to Friday for housekeeping and reception, monthly day 1 to month end for security. The department managers'
Excel is the third. Management has no schedule (fixed hours): its leave comes only from the department file. Any difference
between the three or between any two goes to review with the reason and the difference; matching days are approved
automatically; HR may pass a review item. The system never creates shifts: it links, verifies and reviews.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Literal, Mapping

SourceName = Literal["fingerprint", "schedule", "department"]
SOURCES: tuple[str, ...] = ("fingerprint", "schedule", "department")

# Issue codes the comparator may emit. U9 writes the AR/EN/ZH sentence for each; U10 shows them. Add a code only via U0.
ISSUE_CODES: tuple[str, ...] = (
    "schedule_off_or_leave_but_punched",        # schedule says OFF or a leave, fingerprint has punches
    "official_holiday_but_punched",             # a recorded official holiday carries fingerprint punches
    "department_leave_but_punched",             # department code is a leave/absence code, fingerprint has punches
    "department_present_no_punches",            # department says present (P), fingerprint has no punches
    "schedule_shift_no_punches",                # schedule has a shift, fingerprint has no punches
    "shift_start_outside_window",               # first punch outside the shift's configured match window
    "schedule_department_presence_differs",     # schedule says work, department says leave (or the reverse)
    "schedule_department_leave_differs",        # both name a leave, not the same one
    "fingerprint_incomplete_endpoints",         # fingerprint punches cannot give both an in and an out
    "source_missing",                           # a source that must speak for this employee-day has no entry
    # The month review approved nothing on these days and left them open for HR: a day that agrees across the sources
    # but cannot be approved as it stands is listed with the reason the writer gave, so the open count, the list and the
    # screen carry the same day (11 Dec 2026).
    "attendance_rest_day_has_punches",          # a matching rest day carries a punch: it is work, HR decides
    "attendance_rest_day_not_a_rest_day",       # no punch, but no recorded source calls the day a rest day
    "auto_approval_no_attendance_day",          # the sources agree on a work day and no attendance row exists
    "attendance_rest_day_is_a_leave_day",       # a leave code in a readable source: the day is a leave, not a rest
    "attendance_approving_admin_required",      # the rest-day writer had no signed-in HR user
    "attendance_approval_reason_required",      # the rest-day writer had no usable reason
    "attendance_daily_record_not_found",        # the rest-day writer could not find the row
    "attendance_daily_record_already_approved", # the row is already approved
    "attendance_daily_record_not_reviewable",   # the row's status does not allow approval
    # A day any readable source calls work, with no punch at all, is an absence: it goes to HR, never to the rest-day
    # writer (11 Dec 2026). A holiday that also carries a leave receipt is the same kind of "do not guess".
    "attendance_rest_day_is_absence",
    "attendance_rest_day_leave_receipt_recorded",
    # The lock lives in the writer itself. One code, and the suffix names the lock that is actually holding, so the
    # screen can say which one instead of a generic line (11 Dec 2026).
    "attendance_rest_day_month_locked:leave_month_closed",
    "attendance_rest_day_month_locked:payroll_approved",
    "attendance_rest_day_month_locked:attendance_month_approved",
)


@dataclass(frozen=True)
class DayFacts:
    """What ONE source says about ONE employee on ONE work date. Language-neutral, no wording."""
    source: str
    employee_id: int
    work_date: date
    # fingerprint
    clock_in: datetime | None = None
    clock_out: datetime | None = None
    punch_count: int = 0
    # schedule
    shift_start: time | None = None
    shift_end: time | None = None
    is_off: bool = False
    # schedule (leave name) or department (code such as P, A, S, U, H, W)
    leave_code: str | None = None
    present: bool | None = None              # department code P => True; unknown => None
    evidence_ref: str = ""                   # batch id / file id / week id the unit can open


@dataclass(frozen=True)
class DayContext:
    """Per-day inputs that are NOT facts: who is covered by which sources, and the matching window already configured."""
    employee_id: int
    work_date: date
    has_schedule: bool                       # False for management (fixed hours, no schedule)
    match_before_minutes: int | None = None  # ShiftPattern.match_before_minutes of the scheduled shift (existing number)
    match_after_minutes: int | None = None   # ShiftPattern.match_after_minutes
    official_holiday: bool = False            # the date is in leave_holidays: a rest day known by its date


@dataclass(frozen=True)
class Issue:
    code: str                                # one of ISSUE_CODES
    sources: tuple[str, ...]                 # the sources involved, in SOURCES order
    difference: Mapping[str, str] = field(default_factory=dict)   # source -> short language-neutral value (e.g. "08:02", "OFF", "A")


@dataclass(frozen=True)
class Verdict:
    employee_id: int
    work_date: date
    status: Literal["auto", "review"]        # auto = every voting source agrees; review = at least one issue
    issues: tuple[Issue, ...] = ()
    sources_present: tuple[str, ...] = ()


# Adapter contract. Each adapter module exposes exactly one function with this shape and no side effects:
#   facts_for_month(db, period_start: date, period_end: date) -> dict[tuple[int, date], DayFacts]
# Adapters: app/threeway_adapter_fingerprint.py (U6), app/threeway_adapter_schedule.py (U3/U5 share it: weekly cells + security
# roster), app/threeway_adapter_department.py (U7).
# Comparator contract (U8, pure, no DB): app/threeway_compare.py
#   compare_day(context: DayContext, fingerprint: DayFacts | None, schedule: DayFacts | None,
#               department: DayFacts | None) -> Verdict
