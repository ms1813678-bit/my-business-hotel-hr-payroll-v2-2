"""Experience certificate mechanics: the six-month gate, combined service periods, the leaver's date.

No wording is asserted anywhere because the certificate carries none of ours: the paragraph is Mo's and
is still pending.
"""
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from app import experience_certificate as ec


class Period:
    def __init__(self, start, end=None):
        self.start_date, self.end_date = start, end


class Employee:
    def __init__(self, status="active"):
        self.status = status


def test_six_months_is_the_gate():
    short = ec.state(Employee(), [Period(date(2026, 1, 1))], date(2026, 5, 31))  # 5.03 months
    assert short["eligible"] is False and short["state"] == "below_minimum"
    exactly = ec.state(Employee(), [Period(date(2026, 1, 1))], date(2026, 6, 30))
    assert exactly["months"] >= Decimal("6") and exactly["eligible"] is True
    assert exactly["state"] == "pending" and exactly["document"] == "pending"


def test_open_period_is_clipped_to_the_request_day():
    as_of = date(2026, 3, 1)
    assert ec.service_days([Period(date(2026, 1, 1))], as_of) == 60
    later = date(2026, 12, 31)
    assert ec.service_days([Period(date(2026, 1, 1))], later) == 365


def test_rehire_adds_every_service_period():
    periods = [Period(date(2024, 1, 1), date(2024, 3, 31)), Period(date(2024, 6, 1), date(2024, 9, 30))]
    as_of = date(2024, 9, 30)
    assert ec.service_days(periods, as_of) == (31 + 29 + 31) + (30 + 31 + 31 + 30)
    assert ec.state(Employee(), periods, as_of)["eligible"] is True


def test_a_leaver_is_dated_to_the_last_working_day():
    periods = [Period(date(2024, 1, 1), date(2024, 12, 31))]
    gone = ec.state(Employee(status="left"), periods, date(2026, 6, 30))
    assert gone["date"] == date(2024, 12, 31) and gone["last_working_day"] == date(2024, 12, 31)
    here = ec.state(Employee(), periods, date(2026, 6, 30))
    assert here["date"] == date(2026, 6, 30) and here["last_working_day"] is None


def test_signature_and_stamp_are_part_of_the_mechanics():
    assert ec.state(Employee(), [Period(date(2026, 1, 1))], date(2026, 6, 30))["signatures"] == ("hr_manager", "stamp")


def test_the_module_carries_no_wording_of_ours():
    source = Path(ec.__file__).read_text(encoding="utf-8")
    body = source.split('"""', 2)[-1]  # skip the module docstring
    assert not re.search(r"[\u0600-\u06FF\u4e00-\u9fff]", body), "the certificate text is Mo's, not ours"
