"""A count is not an amount.

The advances card on the dashboard printed «1.00» for one pending request: the count went through fmt_money, which
always prints two decimals, so a counter read as a sum of money on the owner's morning screen (Main, 10 Dec 2026).
This scans every template for a money filter applied to something that reads like a count.
"""

import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"

COUNT_WORDS = re.compile(
    r"(count|pending|drafts?|review|sessions?|employees|days|minutes|shifts|items|rows|qty|quantity)", re.I)

# Money per unit, not a count: a rate is an amount even though its name carries the unit.
AMOUNT_RATES = {
    "minutes_rate": "the price of one minute, an amount in pounds, not a number of minutes",
}


def _money_applications():
    for path in sorted(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"([A-Za-z_][\w.\[\]'\"]*)\|fmt_money", text):
            line = text[:match.start()].count("\n") + 1
            yield path.name, line, match.group(1)


def test_no_count_goes_through_the_money_filter():
    offenders = []
    for name, line, expression in _money_applications():
        leaf = expression.split(".")[-1].split("[")[0].strip("'\"")
        if leaf in AMOUNT_RATES:
            continue
        if COUNT_WORDS.search(leaf):
            offenders.append(f"{name}:{line} {expression}")
    assert not offenders, "a count is printed as money: " + ", ".join(offenders)


def test_every_amount_rate_exception_still_occurs():
    """A recorded exception that stops occurring is dead weight, and dead weight hides the next real case."""
    seen = {expression.split(".")[-1].split("[")[0].strip("'\"") for _, _, expression in _money_applications()}
    for leaf, reason in AMOUNT_RATES.items():
        assert leaf in seen, f"{leaf} is exempt ({reason}) but no template applies fmt_money to it any more"


def test_the_dashboard_counters_use_the_count_filter():
    dashboard = (TEMPLATES / "dashboard.html").read_text(encoding="utf-8")
    assert "metrics.advance_pending|fmtcount" in dashboard
    for counter in ("active_employees", "former_employees", "attendance_review", "leave_drafts",
                    "staff_action_drafts", "payroll_drafts"):
        assert f"metrics.{counter}|fmt_money" not in dashboard, counter
