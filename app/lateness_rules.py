"""Monthly lateness and early-leave rules (Mo's own words, 2 Dec 2026 and 4 Dec 2026 01:00 Cairo).

Pure functions, no database. One call evaluates one employee-month.

Bands (Mo, 4 Dec 2026 01:00):
- late arrival, 1-3 min: never counted and never deducted, even when the counter cancels everything.
- late arrival, 4-8 min: counts toward the counter; a full month allows 6 of them, scaled down for a
  month the employee worked only partly (see month_lateness_limits), and the P15 and P120 permissions sit
  on top of that allowance (Mo 15:48:33, answer 2).
- late arrival, 9 min and over: deducted immediately, full minutes, and NOT counted toward the counter, with a
  permission on the day or without one (Main, 10 Dec 2026, restoring Mo's 4 Dec 2026 01:03 example). This
  supersedes the 4 Dec 2026 line that counted the 9+ late and the 10 Dec line that counted it only when a
  permission covered it. A month at a counter of 8 that also carries a 9-minute late stays at 8 and is not
  cancelled; what it costs is the minutes really over the allowance plus the 9 minutes. Measured on a 6000 basic with an 8-hour day, eight 5-minute lates and one 9-minute late charge
  19 minutes, 7.92: the seventh and eighth tolerated lates are deducted once the counter reaches 8 (4.17),
  and the 9-minute late is 3.75. An earlier version of this comment said the month cost the 9 minutes only,
  and that was wrong about the engine (Main, 10 Dec 2026).
- early departure, 1-6 min: never counted and never deducted.
- early departure, over 6 min: deducted immediately, full minutes, and never counts toward the counter.
- Permission P15 (once a month, arrival only, up to 15 min) and P120 (once a month, arrival or
  departure, up to 120 min), assigned by the HR manager or assistant, cover one event: no deduction,
  and the minutes above the limit are deducted (Mo 15:32). They cannot share a day.
- When the counter reaches the month's cancel threshold (9 in a full month; scaled down for a month the
  employee worked only partly, see month_lateness_limits), every LATENESS exception is cancelled: the
  tolerated 4-8 minute lates, the 9+ minute lates and the permission-covered lateness are deducted, and
  the 1-3 minute lates stay ignored. Early departure is a separate rule set (Mo 4 Dec 2026: "الاثنين
  منفصلين عن بعض"): the cancel does not touch it, and a P120-covered early departure is never deducted
  by the cancel.
- A waived event (HR cancelled its deduction) is forgiven completely: it costs nothing, never counts toward
  the counter, never uses one of the tolerated slots and never raises the warning (Mo, 4 Dec 2026,
  superseding his earlier "money only" answer).
- Money is the exact minutes times the rate, summed over the month and rounded once.
- Warning (alert only, separate from the counter): 5 or more lateness events of 4 minutes and over and
  early departures over 6 minutes per calendar month, permission-covered ones included and the tolerated
  lates excluded (Mo 2 Dec 2026 12:43:56, 14:19:20, 14:20:14, 15:23:58).

Sources: the counter is lateness only (12:43:56, answer 1); a permission covers up to its limit and the
excess is deducted (15:32); a 4-8 minute late counts toward the counter whether a permission covers it or not,
and a 9+ minute late never counts, with or without a permission - the permission changes the money only;
early departures never count (15:31); the tolerated lates and the two permissions sit on top of each other
(15:48:33, answer 2);
a late past the allowance is deducted at once and counts as well (Mo, 4 Dec 2026, superseding his
16:32:00 answer 2), which SEVENTH_TOLERATED_LATE_COUNTS below decides; the minute bands themselves are
Mo's 4 Dec 2026 01:00 message.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from app.payroll_math import money

LATE = "late"
EARLY = "early"
P15 = "P15"
P120 = "P120"
IGNORE_LATE_MAX = 3        # 1-3 min late: never counted, never deducted
IGNORE_EARLY_MAX = 6       # 1-6 min early departure: never counted, never deducted
IMMEDIATE_LATE_MIN = 9     # 9 min and over: deducted at once and counted
TOLERATED_PER_MONTH = 6    # 4-8 min lates tolerated in a full month (still counted); scaled for a partial month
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
    # Minutes charged on each day, with the kind ("late" or "early"), so payroll can price each day at the
    # rate in force on it instead of one rate for the month.
    deducted_by_day: dict = field(default_factory=dict)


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


def month_lateness_limits(employed_days: int, days_in_month: int) -> tuple[int, int]:
    """The month's (cancel threshold, tolerated allowance), scaled by the days actually worked.

    Mo, 4 Dec 2026: a month the employee worked only partly must not be judged more harshly per worked day
    than a full one, so both figures scale with the same floor rule - floor(9 x employed_days /
    days_in_month) and floor(6 x employed_days / days_in_month), each never below 1. Rounding up would make
    a half month harsher: 5 events in 15 days is 0.333 a day against 9 in 31 at 0.290, where 4 in 15 is
    0.267. A full month therefore keeps 9 and 6, and a 15-of-31 month gets 4 and 2. A month with no employed
    day cannot carry an event at all, so it takes the floor of 1 rather than a full month's figure. Both
    paths that run the rules (the payroll close and the pre-approval re-run) take their figures from here and
    nowhere else.
    """
    if days_in_month <= 0:
        raise ValueError("A month needs at least one day.")
    if employed_days < 0:
        raise ValueError("A month of employment cannot be negative.")
    employed_days = min(employed_days, days_in_month)
    cancel_at = max(1, CANCEL_AT * employed_days // days_in_month)
    tolerated_limit = max(1, TOLERATED_PER_MONTH * employed_days // days_in_month)
    return cancel_at, tolerated_limit


def proportional_cancel_threshold(employed_days: int, days_in_month: int) -> int:
    """The 9-event cancel for a month the employee worked only partly (Mo, 4 Dec 2026)."""
    return month_lateness_limits(employed_days, days_in_month)[0]


def evaluate_month(
    events: list[LatenessEvent],
    basic_salary: Decimal,
    daily_hours: Decimal,
    cancel_at: int = CANCEL_AT,
    tolerated_limit: int = TOLERATED_PER_MONTH,
) -> LatenessResult:
    # The guards the old hourly_rate() carried: the formula now divides by daily_hours inline, so a zero divisor has to
    # be a sentence a person can act on, not a ZeroDivisionError.
    if basic_salary < 0 or daily_hours <= 0:
        raise ValueError("Salary must be non-negative and daily hours must be positive.")
    if cancel_at < 1:
        raise ValueError("The cancel threshold must be at least one event.")
    if tolerated_limit < 1:
        raise ValueError("The tolerated allowance must be at least one event.")
    _validate(events)
    ordered = sorted(events, key=lambda e: (e.day, 0 if e.kind == LATE else 1))
    deducted = 0
    deducted_by_day: dict = {}

    def charge(day, kind, minutes):
        if minutes:
            key = (day, kind)
            deducted_by_day[key] = deducted_by_day.get(key, 0) + minutes

    counted = 0
    warning = 0
    tolerated = 0
    pending_lateness = 0  # forgiven lateness minutes, deducted if the lateness counter cancels
    pending_by_day: dict = {}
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
            if m < IMMEDIATE_LATE_MIN and not covered and tolerated < tolerated_limit:
                # Each tolerated late counts toward the counter (Mo 12:43:56): they cost nothing now, and
                # if the month reaches its cancel threshold they are deducted with everything else. The
                # allowance itself scales with the days worked (month_lateness_limits).
                tolerated += 1
                counted += 1
                pending_lateness += m
                # The day is remembered too: if the month cancels, these minutes are charged on the day they
                # happened and priced at that day's rate, so the day rows must carry them (10 Dec 2026).
                pending_by_day[(e.day, LATE)] = pending_by_day.get((e.day, LATE), 0) + m
                continue
            if m < IMMEDIATE_LATE_MIN and not covered:
                # Past the allowance, an uncovered 4-8 minute late is deducted at once and counts toward
                # the warning; it counts toward the counter too (Mo, 4 Dec 2026), which
                # SEVENTH_TOLERATED_LATE_COUNTS below decides.
                warning += 1
                if SEVENTH_TOLERATED_LATE_COUNTS:
                    counted += 1
                deducted += m
                charge(e.day, LATE, m)
                continue
            # A late of 9 minutes or more is deducted at once and never moves the counter, with a permission on the
            # day or without one: the permission covers the minutes only and never the counter, so it neither adds an
            # event nor removes one (Main, 10 Dec 2026, on Mo's own 4 Dec 01:03 example: a month at a counter of 8
            # with a 9-minute late stays at 8, is not cancelled, and costs 3.75). Counting this late is what turned
            # that month into a cancel that charged 20.42 instead of 3.75, every month, for every employee at 8.
            # A covered late in the 4-8 minute band is a different case and still counts: it is the band that feeds
            # the counter, and the permission only pays its minutes.
            if covered and m < IMMEDIATE_LATE_MIN:
                counted += 1
            warning += 1
            if covered:
                pending_lateness += free
                pending_by_day[(e.day, LATE)] = pending_by_day.get((e.day, LATE), 0) + free
                deducted += excess
                charge(e.day, LATE, excess)
            else:
                deducted += m
                charge(e.day, LATE, m)
        else:
            if m <= IGNORE_EARLY_MAX:
                continue  # 1-6 min early departure: never counted, never deducted
            warning += 1
            if covered:
                # early departures never count toward the lateness counter (Mo 15:31), and the lateness
                # cancel does not reach them: a covered early departure costs nothing, cancel or not.
                deducted += excess
                charge(e.day, EARLY, excess)
            else:
                deducted += m
                charge(e.day, EARLY, m)
    cancelled = counted >= cancel_at
    if cancelled:
        deducted += pending_lateness
        for key, minutes in pending_by_day.items():
            deducted_by_day[key] = deducted_by_day.get(key, 0) + minutes
    # Lateness stays on the employee's own daily hours, never the overtime divisor: the owner answered "2 هي صح"
    # (Mo, 7 Dec 2026 through Main) to exactly this question, so nobody "fixes" it to 8 or 9 later.
    # Multiply first, divide last, round once (ORDER-1): the rounded hourly rate cut the quotient before the divide,
    # so 3.835 printed as 3.83.
    amount = money(basic_salary * Decimal(deducted) / (daily_hours * Decimal(30) * Decimal(60)))
    return LatenessResult(deducted, amount, counted, cancelled, warning, warning >= WARNING_AT,
                          deducted_by_day)
