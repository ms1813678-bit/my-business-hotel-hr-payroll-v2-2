"""The monthly report's allowances column says what it carries (11 Dec 2026).

The column sums the leave-balance allowance, which the breakdown prints on its own line below it, so a row with 450 of
leave allowance and 550 of incentives read a column of 1,000 over a breakdown of 550 and 450. No money was duplicated:
the name was the only thing missing. Main's decision: rename the column, move nothing.
"""
from app.i18n import translate_text
from app.report_builder import PAYROLL_FIELD_DEFS

COLUMN = "البدلات والحوافز وبدل الإجازات"


def test_the_allowances_column_names_the_leave_allowance_it_carries():
    labels = dict(PAYROLL_FIELD_DEFS)
    assert labels["pay_allowances"] == COLUMN


def test_the_column_name_reads_in_the_three_languages():
    assert translate_text(COLUMN, "ar") == COLUMN
    assert translate_text(COLUMN, "en") == "Allowances, bonuses and leave allowance"
    assert translate_text(COLUMN, "zh") == "津贴、奖金与假期津贴"


def test_the_summary_line_uses_the_same_name_as_the_column():
    """The same total under two names is the defect again, one level down."""
    import pathlib

    source = pathlib.Path("app/report_builder.py").read_text(encoding="utf-8")
    assert source.count('("' + COLUMN + '", "allowances")') == 2, (
        "the PDF and the Excel summary lines no longer carry the column's own name")
    assert '("البدلات والحوافز", "allowances")' not in source, "a summary line still uses the short name"


def test_a_report_header_wraps_between_its_words_and_never_inside_one():
    """The renamed header broke «الحوافز» across two lines in a narrow cell, and a broken Arabic word reads as two
    words (11 Dec 2026). The screenshots at 1280 are the proof; this holds the rule that produced them."""
    import pathlib
    import re

    css = pathlib.Path("app/static/app.css").read_text(encoding="utf-8")
    rule = re.search(r"\.report-table thead th \{([^}]*)\}", css)
    assert rule, "the report header rule is gone"
    body = rule.group(1)
    assert "word-break: keep-all" in body, "a report header can break a word in half again"
    assert "white-space: normal" in body, "the header stopped wrapping between its words"
