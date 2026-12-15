"""More of the 24-item batch: one row split at a tier the check never resolved."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace


def test_the_split_uses_the_insurance_figure_the_check_resolved(monkeypatch):
    """The check resolved `insured` and then rebuilt the runs from (prior, current_insurance), so a row could be
    checked at one tier and split at another."""
    from app import leave_preview_segments as module

    captured = {}

    def fake_segments(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(module, "month_segments", fake_segments)
    resolved = SimpleNamespace(unresolved_evidence=(), tier=None)
    monkeypatch.setattr(module, "annual_tier_preview", lambda **kwargs: resolved)
    monkeypatch.setattr(module, "counted_insurance_years", lambda **kwargs: Decimal("12"))
    monkeypatch.setattr(module, "insurance_years", lambda prior, current: Decimal("3"))
    monkeypatch.setattr(module, "employee_as_of", lambda employee, entries, month: {
        "hire_date": "2024-01-01", "birth_date": "1990-01-01", "prior_insurance_years": "2",
        "insurance_years_entered_on": None, "_hold_before_entry": False, "previous_service_years": 0,
    })
    policy = SimpleNamespace()
    module.preview_month_segments(employee={}, entries=[], month=date(2026, 12, 1),
                                 policy=policy, current_insurance=Decimal("1"), device_role="primary")
    assert captured["insured"] == Decimal("12")


def test_the_service_year_steps_on_the_completion_day_not_at_the_month_start(monkeypatch):
    """The tier changes on the completion day itself (USER_GUIDE.md:386), and the month's check uses the year reached on
    the first day so that no day is priced at a tier not yet reached.

    Hired on 20 December 2024, on 1 December 2026 the employee has completed two years, so the month is checked at
    service year 3 only from 20 December - which the month's own split carries. The old month-only arithmetic read the
    anniversary month as the new year from the 1st, moving the tier up to a month early (review, 16 Dec 2026).
    """
    from app import leave_preview_segments as module

    captured = {}

    def fake_tier(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(unresolved_evidence=(), tier=1)

    monkeypatch.setattr(module, "annual_tier_preview", fake_tier)
    monkeypatch.setattr(module, "month_segments", lambda **kwargs: [])
    monkeypatch.setattr(module, "counted_insurance_years", lambda **kwargs: Decimal("0"))
    monkeypatch.setattr(module, "employee_as_of", lambda employee, entries, month: {
        "hire_date": "2024-12-20", "birth_date": "1990-01-01", "prior_insurance_years": "0",
        "insurance_years_entered_on": None, "_hold_before_entry": False, "previous_service_years": 0,
    })
    module.preview_month_segments(employee={}, entries=[], month=date(2026, 12, 1),
                                 policy=SimpleNamespace(), current_insurance=Decimal("0"), device_role="primary")
    assert captured["service_year"] == 2
