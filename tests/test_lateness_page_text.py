"""The waive section must say what the rules do: a cancelled day counts toward nothing (Mo, 4 Dec 2026 01:24:13).

The page told HR the opposite - that a cancelled day keeps counting toward the nine and toward the warnings -
while the rules already skip a waived event before any branch. The test ties the sentence to the behaviour, so
neither can drift away from the other again.
"""
import pathlib
from datetime import date
from decimal import Decimal

from app import i18n
from app.lateness_rules import LATE, LatenessEvent as E, evaluate_month

SENTENCE = 'بعد إلغاء الخصم أعد حساب مسير الراتب المسودة. اليوم الملغى لا يُحتسب في عداد التسعة ولا في التنبيهات.'
OLD_SENTENCE = 'بعد إلغاء الخصم أعد حساب مسير الراتب المسودة. اليوم الملغى يبقى محسوبًا في عداد التسعة وفي التنبيهات.'
EN = ('After cancelling a deduction, recalculate the draft payroll. A cancelled day counts toward nothing: '
      'not the monthly count of 9, and not the warnings.')
ZH = '取消扣款后请重新计算草稿工资表。已取消的日子不计入任何统计，也不计入每月9次的计数和提醒。'  # 工资表 for the payroll run (2e9ff93)


def test_the_waive_section_says_a_cancelled_day_counts_toward_nothing():
    template = pathlib.Path("app/templates/lateness_permissions.html").read_text(encoding="utf-8")
    assert SENTENCE in template
    assert OLD_SENTENCE not in template
    assert i18n.EN[SENTENCE] == EN
    assert i18n.ZH[SENTENCE] == ZH
    # and the sentence is true of the rules: a waived event moves neither the counter nor the warnings
    result = evaluate_month([E(date(2026, 11, 1), LATE, 9, waived=True)], Decimal("6000"), Decimal("8"))
    assert (result.counted_events, result.warning_events, result.deducted_minutes) == (0, 0, 0)
