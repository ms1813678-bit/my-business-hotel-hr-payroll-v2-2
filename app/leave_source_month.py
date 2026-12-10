"""The December month earning a carry grant is computed from.

The screen took the newest month earning for the selection and required it to be December. That reads as "the source
is complete" only while December is the newest month posted: posting January of the next year pushed the completed
December out of sight and the screen answered 400 for a grant that was fine (review D8, Main 10 Dec 2026). The
December that exists is the source, whatever months were posted after it.
"""
from sqlalchemy import extract, select

from app.models import LeaveMonthEarning


def completed_december_source(db, employee_id, selection_id):
    """Newest December month earning recorded for this selection, or None when the year is not complete yet."""
    return db.scalars(select(LeaveMonthEarning).where(
        LeaveMonthEarning.employee_id == employee_id,
        LeaveMonthEarning.selection_id == selection_id,
        extract('month', LeaveMonthEarning.month_start) == 12,
    ).order_by(LeaveMonthEarning.month_start.desc()).limit(1)).first()
