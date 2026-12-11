"""A day the month review approved by matching the three sources needs no attendance receipt in the leave register.

The month review is the only place that decides a verdict (app.threeway_review_store.month_verdicts, the same rule the
review itself reads). This module reads that verdict and hands the register one fact per day: the approved attendance
row to attach, plus the sentence that says on the register line why the day passed without a receipt.

Nothing here decides anything. A day with no verdict, a review verdict or a manual verdict gets None back, and the
receipt requirement stays exactly as it is today - no silent leniency for a day whose verdict is missing (Main, 11 Dec
2026). A rest day never comes through here: it registers as W with no attendance row and no receipt.
"""
from __future__ import annotations

from sqlalchemy import select

from app.models import AttendanceDailyRecord

# The register line for a day the month review matched. It is stored on the row as well as shown on the screen, so a
# month opened a year later still says why the day passed without a receipt.
AUTO_REGISTER_NOTE = "تطابق ثلاثي — معتمد تلقائيًا"


def month_verdicts_once(db, period_start, period_end):
    """The month's verdicts, read once per session and month. The register reads them; it never recomputes them."""
    cache = db.info.setdefault("threeway_month_verdicts", {})
    key = (period_start, period_end)
    if key not in cache:
        from app.threeway_review_store import month_verdicts

        cache[key] = month_verdicts(db, period_start=period_start, period_end=period_end)
    return cache[key]


def auto_approved_record(db, *, employee_id, work_date, period_start, period_end):
    """The approved attendance row for a day the month review matched, or None.

    Only a verdict of "auto" qualifies, and the row must already be approved with both times: the register attaches a
    real approval, it never creates one.
    """
    verdict = month_verdicts_once(db, period_start, period_end).get((employee_id, work_date))
    if verdict is None or getattr(verdict, "status", None) != "auto":
        return None
    record = db.scalar(select(AttendanceDailyRecord).where(
        AttendanceDailyRecord.employee_id == employee_id,
        AttendanceDailyRecord.work_date == work_date,
        AttendanceDailyRecord.status == "approved",
    ).order_by(AttendanceDailyRecord.id.desc()))
    if record is None or record.approved_clock_in is None or record.approved_clock_out is None:
        return None
    return record
