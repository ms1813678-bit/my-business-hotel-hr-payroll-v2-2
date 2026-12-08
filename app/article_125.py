"""Article 125 as a warning, never a block (Main's queue item 4, 8 Dec 2026).

The employee's annual leave must reach fifteen days in the leave year, six of them consecutive. The program warns when
the recorded year falls short of either; it does not refuse a clearance and it does not refuse a cash payment. The
warning is written to the audit log at the point the paper or the payment goes out, so the decision to go ahead is
visible afterwards instead of silent: a cash-out writes its line when the payment is confirmed, and a clearance writes
its line when the sheet is printed or issued as Word. A screen that only displays the warning records nothing.

The year judged is the leave year being settled, never the year the paper happens to be printed in: a clearance printed
in January for someone who left in December is about that December's leave year, so January's empty year never raises a
false "fewer than 15 days" (reviewer 3 through Main, 8 Dec 2026).

The rule runs from 8 December 2026 (Main). Before that date nothing is shown or logged, so a payment made earlier is
never rewritten by a rule that did not exist.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

MIN_DAYS = 15
MIN_CONSECUTIVE = 6
EFFECTIVE_FROM = date(2026, 12, 8)

ACTION = "article_125_warning"

SHORT_DAYS_AR = "تحذير المادة 125: أيام الإجازة الفعلية أقل من 15 يومًا في السنة."
NO_LONG_RUN_AR = "تحذير المادة 125: مفيش 6 أيام إجازة متصلة في السنة."


@dataclass(frozen=True)
class Article125Warning:
    """What the year's recorded annual leave came to, and whether the article is short of it."""

    days: int
    longest_run: int

    @property
    def short(self) -> bool:
        return self.days < MIN_DAYS

    @property
    def no_long_run(self) -> bool:
        return self.longest_run < MIN_CONSECUTIVE

    @property
    def warn(self) -> bool:
        return self.short or self.no_long_run

    @property
    def reasons(self) -> tuple[str, ...]:
        found = []
        if self.short:
            found.append("fewer_than_15_days")
        if self.no_long_run:
            found.append("no_6_consecutive_days")
        return tuple(found)


def article_125(dates: Iterable[date]) -> Article125Warning:
    """The warning from the days the year actually records, counted once each however often a day appears."""
    days = sorted(set(dates))
    longest = run = 0
    previous = None
    for day in days:
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        longest = max(longest, run)
        previous = day
    return Article125Warning(len(days), longest)


def annual_leave_dates(db: Session, employee_id: int, year: int) -> list[date]:
    """The days the register records as annual leave ('A') inside that calendar year."""
    from app.models import LeaveRegisterEntry

    return list(db.scalars(select(LeaveRegisterEntry.work_date).where(
        LeaveRegisterEntry.employee_id == employee_id,
        LeaveRegisterEntry.code == "A",
        LeaveRegisterEntry.work_date >= date(year, 1, 1),
        LeaveRegisterEntry.work_date <= date(year, 12, 31),
    ).order_by(LeaveRegisterEntry.work_date)).all())


def warning_for(db: Session, employee_id: int, year: int, *, on: date) -> Article125Warning | None:
    """The warning for that year, or None when the rule is not in force yet on the day being looked at."""
    if on < EFFECTIVE_FROM:
        return None
    return article_125(annual_leave_dates(db, employee_id, year))


def settled_year(service_end: date | None, *, today: date) -> int:
    """The leave year a clearance settles: the year the service ended, or this year while it has not ended."""
    return (service_end or today).year


def drawn_year(evaluated_on: date, source_year: int | None = None) -> int:
    """The leave year a cash-out draws from: the completed source year when one was chosen, else the settlement year."""
    return source_year if source_year is not None else evaluated_on.year


def cash_out_year(db: Session, employee_id: int, leave_type_id: int, evaluated_on: date) -> int:
    """The leave year a cash-out is judged on: the year the released balance was earned, else the payment year.

    One helper for the page, the review and the confirmation, so the three screens can never judge different years.
    """
    from app.leave_cash_out import drawn_source_year

    return drawn_year(evaluated_on, drawn_source_year(db, employee_id=employee_id, leave_type_id=leave_type_id))


def audit(db: Session, *, actor: str, employee_id: int, year: int, warning: Article125Warning, where: str) -> None:
    """The one line that keeps a warning which was shown visible afterwards.

    The warning never blocks, so this line is the whole record that the clerk went ahead knowing. It carries the leave
year the warning was judged on, so a later reader can tell a real short year from a year nobody had reached yet.
    """
    from app.models import AuditLog

    db.add(AuditLog(actor=actor, action=ACTION, entity_type="employee", entity_id=str(employee_id),
                    old_value=f"leave_year={year}", new_value=",".join(warning.reasons), reason=where))
