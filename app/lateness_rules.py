"""Monthly lateness and early-leave rules (Mo's own words, 2 Dec 2026 and 4 Dec 2026 01:00 Cairo).

Pure functions, no database. One call evaluates one employee-month.

Bands (Mo, 4 Dec 2026 01:00):
- late arrival, 1-3 min: never counted and never deducted, even when the counter cancels everything.
- late arrival, 4-8 min: counts toward the counter; the month allows 6 of them, and the P15 and P120
  permissions sit on top of that allowance (Mo 15:48:33, answer 2).
- late arrival, 9 min and over: deducted immediately, full minutes, and counts toward the counter.
- early departure, 1-6 min: never counted and never deducted.
- early departure, over 6 min: deducted immediately, full minutes, and never counts toward the counter.
- Permission P15 (once a month, arrival only, up to 15 min) and P120 (once a month, arrival or
  departure, up to 120 min), assigned by the HR manager or assistant, cover one event: no deduction,
  and the minutes above the limit are deducted (Mo 15:32). They cannot share a day.
- When the counter reaches the month's cancel threshold (9 in a full month; scaled down for a month the
  employee worked only partly, see proportional_cancel_threshold), every LATENESS exception is cancelled: the
  tolerated 4-8 minute lates, the 9+ minute lates and the permission-covered lateness are deducted, and
  the 1-3 minute lates stay ignored. Early departure is a separate rule set (Mo 4 Dec 2026: "الاثنين
  منفصلين عن بعض"): the cancel does not touch it, and a P120-covered early departure is never deducted
  by the cancel.
- A waived event (HR cancelled its deduction) is forgiven completely: it costs nothing, never counts toward
  the counter, never uses one of the six tolerated slots and never raises the warning (Mo, 4 Dec 2026,
  superseding his earlier "money only" answer).
- Money is the exact minutes times the rate, summed over the month and rounded once.
- Warning (alert only, separate from the counter): 5 or more lateness events of 4 minutes and over and
  early departures over 6 minutes per calendar month, permission-covered ones included and the six
  tolerated lates excluded (Mo 2 Dec 2026 12:43:56, 14:19:20, 14:20:14, 15:23:58).

Sources: the counter is lateness only (12:43:56, answer 1); a permission covers up to its limit and the
excess is deducted (15:32); permission-covered lateness counts toward the counter, early departures never
do (15:31); the six tolerated lates and the two permissions sit on top of each other (15:48:33, answer 2);
the 7th and later uncovered late inside the tolerated band is deducted at once and NOT counted
(16:32:00, answer 2), which SEVENTH_TOLERATED_LATE_COUNTS below can flip if Mo answers otherwise;
the minute bands themselves are Mo's 4 Dec 2026 01:00 message.
"""
from dataclasses import dataclass
from decimal import Decimal

from app.payroll_math import hourly_rate, money

LATE = "late"
EARLY = "early"
P15 = "P15"
P120 = "P120"
IGNORE_LATE_MAX = 3        # 1-3 min late: never counted, never deducted
IGNORE_EARLY_MAX = 6       # 1-6 min early departure: never counted, never deducted
IMMEDIATE_LATE_MIN = 9     # 9 min and over: deducted at once and counted
TOLERATED_PER_MONTH = 6    # 4-8 min lates tolerated per month (still counted)
CANCEL_AT = 9              # the counter exceeds 8: every exception is cancelled
WARNING_AT = 5
# Mo, 4 Dec 2026: every late of 4 minutes or more counts toward the counter, including the 7th-and-later
# 4-8 minute lates that are deducted at once. This flag is the one place that decision lives; his earlier
# 2 Dec 2026 16:32:00 answer 2 (deducted but not counted) is superseded.
SEVENTH_TOLERATED_LATE_COUNTS = True
PERMISSION_LIMIT = {P15: 15, P120: 120}


@dataclass(frozen=True)
class LatenessEvent:
    day: object  # date, used for ordering and the one-permission-per-day check
    kind: str  # LATE or EARLY
    minutes: int
    permission: str | None = None  # P15 or P120 assigned by HR to this event
    waived: bool = False  # HR cancelled the deduction: forgiven completely, counts toward nothing (Mo, 4 Dec 2026)


@dataclass(frozen=True)
class LatenessResult:
    deducted_minutes: int
    deduction: Decimal
    counted_events: int
    cancelled: bool
    warning_events: int
    warning: bool


def _validate(events: list[LatenessEvent]) -> None:
    used = [e for e in events if e.permission]
    for e in events:
        if e.kind not in (LATE, EARLY) or e.minutes < 0:
            raise ValueError("Invalid lateness event.")
        if e.permission not in (None, P15, P120):
            raise ValueError("Unknown permission code.")
        if e.permission == P15 and e.kind != LATE:
            raise ValueError("P15 covers an arrival only.")
    for code in (P15, P120):
        if sum(1 for e in used if e.permission == code) > 1:
            raise ValueError(f"{code} can be used once per month.")
    if len({e.day for e in used}) < len(used):
        raise ValueError("P15 and P120 cannot be used on the same day.")


def proportional_cancel_threshold(employed_days: int, days_in_month: int) -> int:
    """The 9-event cancel for a month the employee worked only partly (Mo, 4 Dec 2026).

    ceil(9 x employed_days / days_in_month), never below 1: the cancel point per worked day is then never
    lower than a full month's, so a partial month is never harsher than a full one. A full month keeps 9.
    """
    if days_in_month <= 0:
        raise ValueError("A month needs at least one day.")
    if employed_days <= 0:
        raise ValueError("A month of employment needs at least one day.")
    employed_days = min(employed_days, days_in_month)
    return max(1, -(-CANCEL_AT * employed_days // days_in_month))


def evaluate_month(
    events: list[LatenessEvent], basic_salary: Decimal, daily_hours: Decimal, cancel_at: int = CANCEL_AT
) -> LatenessResult:
    if cancel_at < 1:
        raise ValueError("The cancel threshold must be at least one event.")
    _validate(events)
    ordered = sorted(events, key=lambda e: (e.day, 0 if e.kind == LATE else 1))
    deducted = 0
    counted = 0
    warning = 0
    tolerated = 0
    pending_lateness = 0  # forgiven lateness minutes, deducted if the lateness counter cancels
    for e in ordered:
        if e.waived:
            # Mo, 4 Dec 2026 (supersedes his earlier answer): a waived day is forgiven completely. It never
            # counts toward the 9 counter, never uses one of the six tolerated slots and never raises the
            # warning; it stays visible on the record and costs nothing. Forgiving 15 of 20 late days must
            # leave the 5 he kept at 5, not let the forgiven 15 push the month into a cancel.
            continue
        m = e.minutes
        limit = PERMISSION_LIMIT[e.permission] if e.permission else 0
        covered = bool(e.permission)
        free = min(m, limit)  # partial coverage: minutes above the limit are deducted (Mo 15:32)
        excess = m - free
        if e.kind == LATE:
            if m <= IGNORE_LATE_MAX:
                continue  # 1-3 min: never counted, never deducted, not even after the counter cancels
            if m < IMMEDIATE_LATE_MIN and not covered and tolerated < TOLERATED_PER_MONTH:
                # Each of the six tolerated lates counts toward the counter (Mo 12:43:56): they cost
                # nothing now, and if the month reaches 9 they are deducted with everything else.
                tolerated += 1
                counted += 1
                pending_lateness += m
                continue
            if m < IMMEDIATE_LATE_MIN and not covered:
                # 7th and later uncovered late inside the tolerated band (Mo 16:32:00, answer 2):
                # deducted at once, NOT counted toward the counter, and it counts toward the warning.
                warning += 1
                if SEVENTH_TOLERATED_LATE_COUNTS:
                    counted += 1
                deducted += m
                continue
            counted += 1
            warning += 1
            if covered:
                pending_lateness += free
                deducted += excess
            else:
                deducted += m
        else:
            if m <= IGNORE_EARLY_MAX:
                continue  # 1-6 min early departure: never counted, never deducted
            warning += 1
            if covered:
                # early departures never count toward the lateness counter (Mo 15:31), and the lateness
                # cancel does not reach them: a covered early departure costs nothing, cancel or not.
                deducted += excess
            else:
                deducted += m
    cancelled = counted >= cancel_at
    if cancelled:
        deducted += pending_lateness
    amount = money(hourly_rate(basic_salary, daily_hours) * Decimal(deducted) / Decimal(60))
    return LatenessResult(deducted, amount, counted, cancelled, warning, warning >= WARNING_AT)
