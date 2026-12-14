"""A computed money figure rounds the same way everywhere: half up, once (ORDER-1/ORDER-6).

Three screens rounded a computed amount with `quantize(Decimal("0.01"))`, whose default is banker's rounding, so an
exact half piastre came out one way on the payslip and the other way on the clearance difference, the AI's remaining
balance and the review screen's baseline average. The rule is one: app/payroll_math.money rounds half up.
"""
import re
from decimal import Decimal
from pathlib import Path

from app.payroll_math import money

MODULES = ("app/forms_routes.py", "app/ai_hr_queries.py", "app/pre_payroll_review.py")


def test_an_exact_half_piastre_rounds_up():
    assert money(Decimal("100.005")) == Decimal("100.01")
    assert money(Decimal("2.675")) == Decimal("2.68")


def test_no_money_screen_rounds_with_the_default_mode():
    offenders = []
    for path in MODULES:
        text = Path(path).read_text(encoding="utf-8")
        for match in re.finditer(r'quantize\(\s*Decimal\(\s*["\']0\.01["\']\s*\)\s*\)', text):
            offenders.append(f"{path}:{text[:match.start()].count(chr(10)) + 1}")
    assert offenders == [], offenders
