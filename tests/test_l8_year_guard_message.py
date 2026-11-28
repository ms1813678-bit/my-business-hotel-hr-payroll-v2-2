"""Intended behavior, pinned (decided for the plan of a real start in January 2027 with legacy data bulk-imported
by an administrator): a source year is refused when the opening baseline's effective start is in another year.
So a trial baseline from one year cannot close another year; real baselines are entered for the year they serve."""
from datetime import date

import pytest

from app.leave_completed_year_source import review_completed_year_source
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly  # noqa: F401


MSG = "Source-year baseline needs a separately reviewed year transition"


@pytest.mark.parametrize("source_year", [2024, 2023])
def test_source_year_before_the_baseline_year_refuses(prior_year, source_year):  # noqa: F811
    db, employee, kinds, args = prior_year
    assert employee.hire_date.year == 2025  # the fixture's opening baseline starts in 2025
    with pytest.raises(ValueError, match=MSG):
        review_completed_year_source(db, **{**args, "source_year": source_year})


def test_source_year_after_the_baseline_year_refuses(prior_year, monkeypatch):  # noqa: F811
    """Completed year 2026 against the 2025 baseline. Only the clock is moved to 5 Jan 2027 so that 2026 counts as completed."""
    import app.leave_completed_year_source as module
    from datetime import datetime as real_datetime

    class FutureDatetime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime(2027, 1, 5, 12, 0, tzinfo=tz)

    monkeypatch.setattr(module, "datetime", FutureDatetime)
    db, employee, kinds, args = prior_year
    assert employee.hire_date.year == 2025
    with pytest.raises(ValueError, match=MSG):
        review_completed_year_source(db, **{**args, "source_year": 2026, "reviewed_on": date(2027, 1, 1)})
