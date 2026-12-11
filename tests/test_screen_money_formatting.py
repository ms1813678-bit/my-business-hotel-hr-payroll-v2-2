"""Every money figure a page prints goes through a money filter.

10 Dec 2026: fifteen places printed a money amount raw - no thousands separator, or two decimals where the page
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
    "advances", "reward", "sanction", "price", "cost", "total", "subtotal",
}
# These say what the figure IS, not that it is money: a count, an id, a label, a duration.
NOT_MONEY_ENDINGS = (
    "_count", "_records", "_pages", "_id", "_label", "_hint", "_percent", "_rate", "_days", "_hours",
    "_minutes", "_months", "_years", "_number", "_at", "_on", "_date", "_text",
)
# A name that carries one of these says what the figure IS - a count of records, a number of days, a word - so it is
# not money even when another part of the name is (`days_total`, `totals.count`, `allowance_gap_names`).
NOT_MONEY_PARTS = {
    "count", "counts", "days", "hours", "minutes", "pages", "records", "entries", "rows", "names", "words",
    "word", "percent", "rate", "id", "label", "hint", "number", "date", "time", "source", "kind", "type",
    "status", "flag",
}
# Attributes whose value is machine input or layout, never a figure a person reads.
NON_DISPLAY_ATTRIBUTES = {
    "min", "max", "step", "style", "class", "id", "href", "action", "method", "name", "for", "form",
    "colspan", "rowspan", "width", "height", "size", "tabindex", "dir", "lang", "type", "inputmode",
    "pattern", "autocomplete", "rel", "target", "scope", "charset", "content",
}
# Any of these filters formats the figure for a page.
# `printed_pounds` (app/print_amounts.py) is a real money filter: it prints the whole pound Mo asked for, so the guard
# reads it as money instead of the pages being changed back to `fmt_money` and the piastres returning (11 Dec 2026).
MONEY_FILTERS = ("fmt_money", "fmt_pounds", "money_text", "pay_preview_amount", "fmtnum", "daily_ot_display",
                 "printed_pounds")
# A filter that renders something money cannot be: a count of records (`fmtcount` prints a grouped integer, no
# decimals) or a month. A money word inside one of these is a figure of another kind - `metrics.advance_pending` is
# `count(AdvanceRequest.id)` under «سلف قيد الإجراء» - so the guard reads the filter, not only the name
# (10 Dec 2026: fix the matching, never add an allowlist entry).
NON_MONEY_FILTERS = ("fmtcount", "fmt_month", "month_label", "fmt_d", "fmt_dt", "fmt_time")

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
    # Counts and days printed beside their own label. The widened guard flags any `total`, which is what caught
    # `{{ row.total }}` as money (10 Dec 2026); these are the rows where the same word is a count of records.
    ("attendance_months.html", "month.total"): "a count of day records in the month, under its own label",
    ("attendance_months.html", "month.blocking_total"): "a count of records blocking the month close",
    ("attendance_reconcile.html", "summary.total"): "a count of day records in the compared month",
    ("audit.html", "total"): "a count of log entries, under its own heading",
    ("employees.html", "total"): "a count of matching employees in the results line",
    ("employees.html", "tiles.att_total"): "days of attendance in the month, printed as present over total",
    ("employees.html", "'%g'|format(tiles.leave_balance|float)"): "a leave balance in days, printed beside its day label",
    ("leave.html", "sick_missing_total"): "sick days without a certificate, in days",
    ("leave_departments.html", "item.balance.after"): "the annual balance in days after this day",
    ("leave_departments.html", "item.balance.ledger"): "the annual balance in days recorded in the ledger",
    ("leave_departments.html", "item.balance.pending"): "the annual balance in days recorded and not yet posted",
    ("leave_departments.html", "page.total"): "a count of pages in the compared workbook",
    ("leave_opening_rebind.html", "plan.amounts[code]"): "a leave balance in days for one category",
    ("leave_reconciliation_editor.html", "r.ledger_total_separate"): "a balance in days, in the exact-values details",
}


def _shown(name: str, expression: str) -> str:
    return name + ": " + "{{ " + expression + " }}"


def _expressions(html: str):
    """Every `{{ }}` in the template, attributes included.

    Attribute values were dropped before, so `value="{{ x.amount }}"` printed a raw amount that the guard never saw
    (10 Dec 2026). A figure is a figure wherever it is printed.
    """
    for match in re.finditer(r"\{\{(.*?)\}\}", html, re.S):
        before = html[: match.start()]
        if before.rfind("<") > before.rfind(">"):
            # Inside a tag: a figure a person reads (value=, placeholder=, title=, alt=) is still a figure, but a
            # data-, min=, style= or class= value is machine input, not something printed for a person.
            attribute = re.search(r"([A-Za-z_:][-A-Za-z_0-9:.]*)\s*=\s*[\"']?$", before)
            tag = before[before.rfind("<"):]
            if attribute and (attribute.group(1).lower().startswith(("data-", "aria-"))
                              or attribute.group(1).lower() in NON_DISPLAY_ATTRIBUTES):
                continue
            if attribute and attribute.group(1).lower() == "value" and 'type="number"' in tag.replace("'", '"'):
                # A number input's own value: the browser submits it back exactly as typed, so a thousands
                # separator would break the field. It is not a printed figure.
                continue
        yield match.group(1).strip()


def _is_money(expression: str) -> bool:
    """True when ANY name in the expression is a money name, whatever shape the expression has.

    Reading only the last name left three holes (10 Dec 2026): `{{ row.total }}` (total was not in the set),
    `{{ x.amount|default('0') }}` (a non-money filter made the whole expression look formatted) and
    `{{ x.amount if flag else 0 }}` (the last name was the literal 0). The rule is the plain one: a money name
    anywhere in the expression must go through a money filter. Names that say what the figure IS - a count, a rate,
    a date - are skipped one by one, so `advance_deduction_days` is not money and `advance` is.
    """
    if any(filter_name in expression for filter_name in MONEY_FILTERS):
        return False
    if any(filter_name in expression for filter_name in NON_MONEY_FILTERS):
        return False
    if "tojson" in expression:
        return False   # a value handed to the page's own script, not a figure a person reads
    # A whole expression that is one call formats the figure itself: {{ days(x) }}, {{ kv('a', value) }},
    # {{ audit_detail(entry.old_value) }}. String literals are the helper's own arguments, never a figure.
    if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.]*\(.*\)", expression.strip(), re.S):
        return False
    without_literals = re.sub(r"'[^']*'|\"[^\"]*\"", "''", expression)
    for name in re.findall(r"[A-Za-z_][A-Za-z_0-9]*", without_literals):
        lowered = name.lower()
        if lowered.startswith("is_") or lowered.endswith(NOT_MONEY_ENDINGS):
            continue
        parts = set(lowered.split("_"))
        if parts & NOT_MONEY_PARTS:
            continue
        if parts & MONEY_PARTS:
            return True
    return False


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


def test_the_shapes_that_used_to_slip_through_are_caught():
    """The three holes the reviewer injected, plus an attribute value the guard never read (10 Dec 2026)."""
    for expression in ("row.total", "x.amount|default('0')", "x.amount if flag else 0", "x.total if flag else 0"):
        assert _is_money(expression), expression
    assert list(_expressions('<input value="{{ x.amount }}">')) == ["x.amount"], "an attribute value is printed"
    assert list(_expressions('<input type="number" value="{{ x.amount }}">')) == [], "a number input submits its value"


def test_a_figure_that_is_a_count_or_a_day_is_not_money():
    for expression in ("totals.count", "days_total", "allowance_gap_names", "due_word[lang]",
                       "source.salary_source", "values.salary_words_ar",
                       # The wider `total` rule must not flag a count or a day count that merely ends in `total`
                       # (10 Dec 2026). The name is read whole, so these stay out without an allowlist entry.
                       "x.total_days", "run.total_count", "att_total_days"):
        assert not _is_money(expression), expression


def test_printed_pounds_prints_a_whole_pound_instead_of_the_raw_figure():
    """The filter the guard now trusts must actually format: a whole-pound value, halves up, never the raw piastres
    (Mo, 6 Dec 2026: printed amounts carry no piastres)."""
    from decimal import Decimal

    from app.print_amounts import printed_pounds

    printed = printed_pounds(Decimal("6000.60"))
    assert printed == Decimal("6001")
    assert str(printed) == "6001"                      # no ".60" left for a printed cell to show
    assert printed_pounds(Decimal("12.50")) == Decimal("13")   # halves go up
    assert printed_pounds("1001.00") == Decimal("1001")
    assert printed_pounds(Decimal("0.40")) == Decimal("0")
    import pytest

    with pytest.raises(ValueError):
        printed_pounds(Decimal("NaN"))
