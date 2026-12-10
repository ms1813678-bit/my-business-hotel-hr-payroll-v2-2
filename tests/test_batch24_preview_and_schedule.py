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


def test_the_service_year_is_the_anniversary_month_not_the_day(monkeypatch):
    """A recorded rule with nothing guarding it: the tier classification steps at the START of the anniversary month.

    Hired on 20 December 2024, the whole of December 2026 is service year 3. A day rule counted at the first of the
    month would still say 2, because the anniversary falls on the 20th - that is what this test refuses.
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
    assert captured["service_year"] == 3
