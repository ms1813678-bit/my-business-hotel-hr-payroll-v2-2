"""Shift-schedule adapter, weekly part (U3). U5 owns the security (monthly) part of the same adapter.

Contract (docs/THREEWAY_CONTRACTS.md): an adapter exposes facts_for_month(db, period_start, period_end) ->
dict[(employee_id, date), DayFacts] with no side effects. U5 completes that function for security; this module provides
the weekly half it calls. Housekeeping and reception weeks run Saturday to Friday, and the stored cells are keyed by
work date, so a week that straddles two months needs no special case here.
"""
from __future__ import annotations

from datetime import date

from app.schedule_return import facts_from_cell, week_cells
from app.threeway_types import DayFacts


def weekly_facts_for_month(db, start: date, end: date) -> dict[tuple[int, date], DayFacts]:
    """What the returned weekly schedule says for each employee-day in [start, end]."""
    return {(row[0], row[1]): facts_from_cell(row) for row in week_cells(db, start, end)}


def facts_for_month(db, start: date, end: date) -> dict[tuple[int, date], DayFacts]:
    """The whole schedule source: the weekly cells for housekeeping and reception, the approved roster for security.

    Both halves are keyed by (employee, work date), so one month holds both without a special case. This is the name
    docs/THREEWAY_CONTRACTS.md fixes, and the one the review store calls.
    """
    from app.threeway_adapter_security import security_facts_for_month

    facts = weekly_facts_for_month(db, start, end)
    facts.update(security_facts_for_month(db, start, end))
    return facts
