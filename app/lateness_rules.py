"""Monthly lateness and early-leave rules (rules relayed by the parent from Mo's chat, 2 Dec 2026 00:15 to 15:33).

Pure functions, no database. One call evaluates one employee-month.

Events (minutes are whole minutes, seconds dropped before this module):
- late arrival, 1-2 min: ignored always (also after the 9th).
- late arrival, 3-5 min: tolerated for the first 6 per month, no deduction, NOT counted toward the 9.
  The 7th and later is deducted at once and also NOT counted toward the 9.
- late arrival, 6+ min: deducted at once, full minutes, counted toward the 9.
- early leave, 1-3 min: ignored. Above 3 min: deducted at once, full minutes,
  NOT counted toward the 9.
- Permission P15 (once a month, arrival only, up to 15 min) and P120 (once a
  month, arrival or departure, up to 120 min), assigned by HR manager or
  assistant, cover one event: no deduction. They cannot share a day.
- When the counted events reach 9, every exception is cancelled: all lateness
  and early leave above the ignore limits is deducted, including tolerated and
  permission-covered ones. 1-2 min lates stay ignored.
- A waived event (HR cancelled its deduction) costs nothing but is otherwise treated as usual: it still counts toward
  the 9, the warning and the 6 tolerated slots.
- Money is the exact minutes times the rate, summed over the month and rounded once.
- Warning (alert only): 5 or more late/early events per calendar month that count
  after tolerance, permission-covered ones included, tolerated 3-5 min lates excluded.

Judgment calls not stated by the owner (flagged to the parent): covered events
count toward the 9 (arrivals only; early leaves never do); covered 3-5 min lates count toward the 9 (Mo 15:33); the 7th and later uncovered 3-5 min late is deducted at once, NOT counted toward the 9 (Mo 16:32), but counts toward the warning (my call);
(owner answered 15:32: a permission covers up to its limit, the excess is deducted).
"""
from dataclasses import dataclass
from decimal import Decimal

from app.payroll_math import hourly_rate, money

LATE = "late"
EARLY = "early"
P15 = "P15"
P120 = "P120"
TOLERATED_PER_MONTH = 6
CANCEL_AT = 9
WARNING_AT = 5
PERMISSION_LIMIT = {P15: 15, P120: 120}


@dataclass(frozen=True)
class LatenessEvent:
    day: object  # date, used for ordering and the one-permission-per-day check
    kind: str  # LATE or EARLY
    minutes: int
    permission: str | None = None  # P15 or P120 assigned by HR to this event
    waived: bool = False  # HR cancelled the deduction (Mo 18:41): money only, still counts toward the 9 and the warnings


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


def evaluate_month(
    events: list[LatenessEvent], basic_salary: Decimal, daily_hours: Decimal
) -> LatenessResult:
    _validate(events)
    ordered = sorted(events, key=lambda e: (e.day, 0 if e.kind == LATE else 1))
    deducted = 0
    counted = 0
    warning = 0
    tolerated = 0
    pending_exceptions = 0  # minutes forgiven so far, deducted if the month cancels
    for e in ordered:
        m = e.minutes
        limit = PERMISSION_LIMIT[e.permission] if e.permission else 0
        covered = bool(e.permission)
        free = min(m, limit)  # partial coverage: minutes above the limit are deducted (Mo 15:32)
        excess = m - free
        if e.kind == LATE:
            if m <= 2:
                continue
            if m <= 5 and not covered and tolerated < TOLERATED_PER_MONTH:
                tolerated += 1  # tolerated lates are not counted toward the 9 (Mo 12:43 wording)
                pending_exceptions += 0 if e.waived else m
                continue
            if m <= 5 and not covered:
                # 7th and later tolerated-size late (Mo 16:32): deducted at once, NOT counted toward the 9.
                # It counts toward the warning like a deducted early leave (my judgment call, not stated by Mo).
                warning += 1
                deducted += 0 if e.waived else m
                continue
            counted += 1
            warning += 1
            if covered:
                pending_exceptions += 0 if e.waived else free
                deducted += 0 if e.waived else excess
            else:
                deducted += 0 if e.waived else m
        else:
            if m <= 3:
                continue
            warning += 1
            if covered:
                # early leaves never count toward the 9, covered or not (Mo 15:31)
                pending_exceptions += 0 if e.waived else free
                deducted += 0 if e.waived else excess
            else:
                deducted += 0 if e.waived else m
    cancelled = counted >= CANCEL_AT
    if cancelled:
        deducted += pending_exceptions
    amount = money(hourly_rate(basic_salary, daily_hours) * Decimal(deducted) / Decimal(60))
    return LatenessResult(deducted, amount, counted, cancelled, warning, warning >= WARNING_AT)
