"""Equality at the six-month boundary through the real evidence function.

Fails if the production comparison changes from strictly-before to on-or-before.
"""
from datetime import date

from app.leave_termination_evidence import read_termination_evidence
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_termination_evidence import setup


def test_production_equality(history_context):
    db, e, args = setup(history_context)
    e.hire_date = date(2025, 9, 15)
    db.flush()
    r = read_termination_evidence(db, **args)
    assert r.six_month_boundary == date(2026, 3, 15)
    assert r.under_six_months is False


def test_production_inclusive_counting_around_the_boundary(history_context):
    """Both the hire day and the last day count: hire 16 Sep .. 15 Mar is exactly six months."""
    db, e, args = setup(history_context)
    for hire, under in ((date(2025, 9, 15), False), (date(2025, 9, 16), False), (date(2025, 9, 17), True)):
        e.hire_date = hire
        db.flush()
        r = read_termination_evidence(db, **args)
        assert r.under_six_months is under, hire
        assert r.six_month_boundary == date(2026, 3, hire.day)
