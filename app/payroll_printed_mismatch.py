"""The card says a payslip's printed lines do not add up, instead of showing stored figures as if they were printed.

`printed_payslip_lines` refuses a payslip whose whole-pound lines do not add up, and the card then falls back to the
stored figures in piastres. That fallback is invisible: a broken payslip looked exactly like a good one (11 Dec 2026).
The rule that produced the refusal is not restated here - this module only names who it happened to, in the page's
language, so the owner is not left reading figures he cannot trust.
"""
from __future__ import annotations

_LABELS = {
    "ar": {
        "sentence": "قسيمة هؤلاء الموظفين لا تتجمع أرقامها المطبوعة، فالكارت يعرض الأرقام المخزّنة كما هي: {names}. "
                    "راجع القسيمة قبل الاعتماد.",
        "and": "، ",
    },
    "en": {
        "sentence": "The printed figures on these payslips do not add up, so the card shows the stored figures as they "
                    "are: {names}. Check the payslip before approving.",
        "and": ", ",
    },
    "zh": {
        "sentence": "以下员工的工资单打印数字无法核对一致，卡片显示的是原始存储数字：{names}。请在批准前核对工资单。",
        "and": "、",
    },
}


def notice(names: list[str], language: str) -> dict | None:
    """The sentence and the names it names, in the page's language, or None when every payslip adds up."""
    names = [name for name in names if name]
    if not names:
        return None
    labels = _LABELS.get(language, _LABELS["ar"])
    return {"sentence": labels["sentence"].replace("{names}", labels["and"].join(names)), "names": names}
