"""Decision 5: the 30-day tier start shown on the insurance-years page is the EARLIEST of the three triggers.

Pure helper test, synthetic dates. The engine's own day_tier already gives 30 at whichever trigger comes first; this
pins the date the screen promises to HR.
"""
from datetime import date
from types import SimpleNamespace


def _employee(hire=None, birth=None):
    return SimpleNamespace(hire_date=hire, birth_date=birth)


def _policy(insurance=True, age50=True):
    return SimpleNamespace(tier30_by_insurance_years=insurance, tier30_by_age_50=age50)


def test_service_years_beat_a_later_insurance_date():
    from app.insurance_years_routes import _thirty_start
    # 10 service years on 2034-03-01, insurance 10 years only on 2036-01-01.
    assert _thirty_start(_employee(hire=date(2024, 3, 1)), date(2026, 12, 3), date(2036, 1, 1), _policy()) == date(2034, 3, 1)


def test_age_fifty_earlier_than_both_is_the_answer():
    from app.insurance_years_routes import _thirty_start
    # Born 1990-05-01: age 50 on 2040-05-01, ten service years on 2044-01-01, insurance on 2045-01-01.
    assert _thirty_start(_employee(hire=date(2034, 1, 1), birth=date(1990, 5, 1)),
                         date(2026, 12, 3), date(2045, 1, 1), _policy()) == date(2040, 5, 1)


def test_a_trigger_already_passed_reads_as_started_and_switched_off_triggers_do_not_count():
    from app.insurance_years_routes import _thirty_start
    employee = _employee(hire=date(2010, 1, 1), birth=date(1990, 5, 1))
    assert _thirty_start(employee, date(2026, 12, 3), date(2030, 1, 1), _policy()) == 'started'   # 10 service years in 2020
    assert _thirty_start(_employee(birth=date(1990, 5, 1)), date(2026, 12, 3), None, _policy(age50=False)) is None
    assert _thirty_start(_employee(), date(2026, 12, 3), 'started', _policy()) == 'started'


def test_the_thirty_day_column_has_no_start_for_the_45_day_category():
    """Article 124 of law 14/2025 (reviewer, 9 Dec 2026): a person with a disability is on 45 days, so the page must
    not promise them a 30-day start."""
    from app.insurance_years_routes import _thirty_start
    employee = _employee(hire=date(2024, 3, 1))
    employee.disability_category = True
    assert _thirty_start(employee, date(2026, 12, 3), date(2036, 1, 1), _policy()) is None
