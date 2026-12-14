"""A computed money figure rounds the same way everywhere: half up, once (ORDER-1/ORDER-6).

Three screens rounded a computed amount with `quantize(Decimal("0.01"))`, whose default is banker's rounding, so an
exact half piastre came out one way on the payslip and the other way on the clearance difference, the AI's remaining
balance and the review screen's baseline average. The rule is one: app/payroll_math.money rounds half up.

The first version of this guard named three files and matched one literal spelling, so a new rounding in a fourth file,
or one written with a variable quantum, would have passed it. It now reads every module under app/: a call that names
ROUND_HALF_UP is the rule itself, and every other call has to be recorded here with the reason it is not a money
rounding. A recorded call that no longer exists fails the guard too, so the list cannot quietly grow stale.
"""
from decimal import Decimal
from pathlib import Path

from app.payroll_math import money

# (file, a distinctive piece of the line) -> why this quantize call is not a money rounding that needs money().
NOT_MONEY = {
    ("app/money_input.py", "if amount != amount.quantize(CENT):"):
        "detects a third decimal before refusing it; nothing is rounded here",
    ("app/money_input.py", "return amount.quantize(CENT)"):
        "completes 100.5 to 100.50 after the two-decimal check; no digit is dropped",
    ("app/ai_agent.py", "daily_hours.quantize"):
        "a daily-hours bound on a duration, never a money figure",
    ("app/ai_agent.py", 'new_value.quantize(Decimal("0.01")) <= 0'):
        "the same daily-hours bound, on the value the assistant proposes",
    ("app/sync_apply_writer.py", "obj.daily_hours.quantize"):
        "a daily-hours bound on a duration, never a money figure",
    ("app/salary_notices.py", "if new != new.quantize"):
        "refuses a typed salary with a third decimal instead of rounding it",
    ("app/salary_words.py", "amount != amount.quantize"):
        "refuses an amount with a third decimal before writing it in words",
    ("app/advance_policy.py", "number = Decimal(value).quantize"):
        "a policy percentage, not an amount of money",
    ("app/payroll_allowances.py", "return Decimal(value).quantize"):
        "the regex above already limits the text to two decimals, so nothing is rounded",
    ("app/experience_certificate.py", "DAYS_PER_MONTH).quantize"):
        "months of service, a duration the certificate states, not money",
    ("app/advance_repayment_schedule.py", "(Decimal(cents) * CENT).quantize"):
        "cents multiplied by CENT is exact; the quantum only fixes the exponent",
}


def test_an_exact_half_piastre_rounds_up():
    assert money(Decimal("100.005")) == Decimal("100.01")
    assert money(Decimal("2.675")) == Decimal("2.68")


def _quantize_lines():
    for path in sorted(Path("app").rglob("*.py")):
        relative = path.as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if ".quantize(" in line and not line.lstrip().startswith("#"):
                yield relative, number, line


def test_no_money_rounding_in_app_uses_the_default_mode():
    """Every quantize call either names ROUND_HALF_UP or is recorded here as not being a money rounding."""
    offenders, used = [], set()
    for relative, number, line in _quantize_lines():
        if "ROUND_HALF_UP" in line:
            continue
        matches = [key for key in NOT_MONEY if key[0] == relative and key[1] in line]
        if not matches:
            offenders.append(f"{relative}:{number}: {line.strip()}")
        used.update(matches)
    assert offenders == [], offenders
    assert used == set(NOT_MONEY), sorted(set(NOT_MONEY) - used)


def test_the_scan_covers_every_module_under_app():
    """The guard reads the whole package, not a list of files someone remembered to add."""
    files = {relative for relative, _, _ in _quantize_lines()}
    assert "app/payroll_math.py" in files          # the rule itself, which names ROUND_HALF_UP
    assert "app/advance_repayment_schedule.py" in files
    assert len(list(Path("app").rglob("*.py"))) > 100
