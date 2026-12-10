"""Every money figure a page prints goes through a money filter.

Main, 10 Dec 2026: fifteen places printed a money amount raw - no thousands separator, or two decimals where the page
prints whole pounds - and not one of them turned a test red, because the date guard swept every template and money had no
guard at all. This is that guard. It reads every `{{ }}` a template shows, ignores the ones inside a tag attribute (a
value=, a min=, a data-), and refuses an expression whose last name is a money name unless it goes through a money
filter. The allowlist is keyed by (file, expression), never by line: a new line landing on an old number must not
inherit its permission. Every entry carries the one-line reason it is allowed, and an entry that stops being flagged
fails the test, so the list cannot rot.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = sorted((ROOT / "app" / "templates").glob("*.html"))

# The last name in the expression decides: a money word as a whole part of it.
MONEY_PARTS = {
    "amount", "amounts", "salary", "net", "basic", "deduction", "deductions", "allowance", "allowances",
    "bonus", "bonuses", "paid", "due", "remaining", "balance", "earnings", "carried", "gross", "advance",
    "advances", "reward", "sanction", "price", "cost",
}
# These say what the figure IS, not that it is money: a count, an id, a label, a duration.
NOT_MONEY_ENDINGS = (
    "_count", "_records", "_pages", "_id", "_label", "_hint", "_percent", "_rate", "_days", "_hours",
    "_minutes", "_months", "_years", "_number", "_at", "_on", "_date", "_text",
)
# Any of these filters formats the figure for a page.
MONEY_FILTERS = ("fmt_money", "fmt_pounds", "money_text", "pay_preview_amount")

# (file, expression) -> why it is allowed to print without a money filter. Keep this list short.
ALLOWED = {
    ("leave_cash_out.html", "plan.balance"): "a leave balance in days, printed beside its exact day value",
    ("leave_cash_out.html", "saved.ledger[0].amount"): "the ledger row's day amount, under a column titled exact days",
    ("leave_month_earning.html", "row.amount"): "the ledger row's day amount, under a column titled exact days",
    ("leave_month_earning.html", "held.amount"): "held days for a month, not money",
    ("leave_reconciliation_editor.html", "r.released_scenario_balance"): "a scenario balance in days, in the exact-values details",
    ("leave_month_preview.html", "r.annual_balance"): "an annual balance in days",
    ("leave_month_preview.html", "r.holiday_balance"): "an official-holiday balance in days",
    ("leave_month_preview.html", "r.weekly_balance"): "a weekly-rest balance in days",
    ("leave_workbench.html", "amount"): "a balance in days from the leave ledger",
    ("leave_zero_decision.html", "plan.zeroed_amount"): "zeroed days, printed beside the same value through days()",
    ("overtime_day_review.html", "award.amount_unrounded"): "the exact figure before rounding, shown only under details",
    ("overtime_day_review.html", "review.amount"): "the exact figure before rounding, shown only under details",
}


def _shown(name: str, expression: str) -> str:
    return name + ": " + "{{ " + expression + " }}"


def _expressions(html: str):
    """Every `{{ }}` in the template, with the ones inside a tag attribute dropped."""
    for match in re.finditer(r"\{\{(.*?)\}\}", html, re.S):
        before = html[: match.start()]
        # Inside a tag when the last '<' comes after the last '>'.
        if before.rfind("<") > before.rfind(">"):
            continue
        yield match.group(1).strip()


def _last_name(expression: str) -> str:
    """The outermost value the page shows.

    A helper call formats the figure itself - `{{ days(x) }}`, `{{ amount(x) }}`, `{{ field_hint(...) }}` - so the name
    that decides is the callee, not its argument, and a call is never flagged.
    """
    if expression.rstrip().endswith(")"):
        return ""
    names = re.findall(r"[A-Za-z_][A-Za-z_0-9]*", expression)
    return names[-1] if names else ""


def _is_money(expression: str) -> bool:
    if any(filter_name in expression for filter_name in MONEY_FILTERS):
        return False
    name = _last_name(expression)
    if not name or name.lower().startswith("is_") or name.lower().endswith(NOT_MONEY_ENDINGS):
        return False
    return any(part in MONEY_PARTS for part in name.lower().split("_"))


def _flagged():
    found = set()
    for path in TEMPLATES:
        for expression in _expressions(path.read_text(encoding="utf-8")):
            if _is_money(expression):
                found.add((path.name, expression))
    return found


def test_no_page_prints_a_money_figure_without_a_money_filter():
    found = _flagged()
    unexplained = sorted(_shown(name, expression) for name, expression in found - set(ALLOWED))
    assert unexplained == [], (
        "money printed raw; format it on the page (fmt_money) or write the reason in ALLOWED:\n"
        + "\n".join(unexplained)
    )


def test_the_allowlist_has_no_entry_that_stopped_being_flagged():
    """An exception that no longer occurs must fail, or the list grows into a permission for everything."""
    stale = sorted(_shown(name, expression) for name, expression in set(ALLOWED) - _flagged())
    assert stale == [], "these allowlist entries no longer match anything; remove them:\n" + "\n".join(stale)


def test_every_allowlist_entry_carries_a_reason():
    empty = sorted(f"{name}: {expression}" for (name, expression), reason in ALLOWED.items() if not reason.strip())
    assert empty == []
