"""Service days are never negative: unusable dates show as incomplete."""
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from app.leave_termination_evidence import service_days_since_hire

INCOMPLETE = 'غير مكتمل — تاريخ التعيين أو نهاية العمل غير متاح'


def test_valid_dates_count_days_and_same_day_is_zero():
    assert service_days_since_hire(date(2026, 2, 25), date(2026, 3, 15)) == 18
    assert service_days_since_hire(date(2026, 3, 15), date(2026, 3, 15)) == 0


def test_hire_after_end_or_unusable_dates_are_none_never_negative():
    assert service_days_since_hire(date(2026, 4, 1), date(2026, 3, 15)) is None
    assert service_days_since_hire(None, date(2026, 3, 15)) is None
    assert service_days_since_hire(date(2026, 2, 25), None) is None
    assert service_days_since_hire('2026-02-25', date(2026, 3, 15)) is None


def test_template_shows_incomplete_not_a_number():
    src = (Path(__file__).resolve().parents[1] / 'app/templates/leave_termination.html').read_text(encoding="utf-8")
    row = next(l for l in src.splitlines() if 'أيام الخدمة منذ التعيين' in l)
    out = Environment().from_string(row).render
    assert INCOMPLETE in out(service_days=None)
    assert '-' not in out(service_days=18).replace('<td>', '')
    assert INCOMPLETE not in out(service_days=18)
