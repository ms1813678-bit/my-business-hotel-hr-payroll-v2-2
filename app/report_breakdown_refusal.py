"""What the reports screens say when a payslip's own lines do not add up (11 Dec 2026).

`app.report_builder.ReportBreakdownDoesNotAddUp` refuses a month whose printed lines are more than whole-pound rounding
away from the stored net. It inherits RuntimeError, so nothing caught it: `/reports/view`, `/reports/monthly.xlsx` and
`/reports/monthly.pdf` answered a bare 500 with the generic sentence, and the developer message (which names the
employee) only reached the log. The owner was told nothing about which payslip or by how much.

The sentence is built here, in the page's language, from the exception's own figures - the employee's code and the
difference - so the screen, the workbook and the PDF all say the same thing and nothing is recomputed.
"""
from __future__ import annotations

_LABELS = {
    "ar": {
        "heading": "تعذر إنشاء التقرير",
        "sentence": "سطور قسيمة الموظف {employee} لا تجمع إلى الصافي المحفوظ: الفرق {gap} ج.م. لم يُنشأ التقرير؛ "
                    "راجع بند الراتب قبل إصداره.",
    },
    "en": {
        "heading": "The report was not produced",
        "sentence": "The payslip lines for employee {employee} do not add up to the stored net: the difference is "
                    "{gap}. The report was not produced; check the payroll item before issuing it.",
    },
    "zh": {
        "heading": "未能生成报告",
        "sentence": "员工 {employee} 的工资单各行相加与保存的实发金额不一致：差额为 {gap}。报告未生成；"
                    "请在生成前核对工资条目。",
    },
}


def _labels(language: str) -> dict:
    return _LABELS.get(language, _LABELS["ar"])


def heading(language: str) -> str:
    return _labels(language)["heading"]


def sentence(exc, language: str) -> str:
    """The refusal as the owner reads it: who, and by how much. The figures come from the exception."""
    employee = getattr(exc, "employee", None) or "?"
    gap = getattr(exc, "gap", None)
    shown = f"{int(gap):,}" if gap is not None and int(gap) == gap else ("?" if gap is None else str(gap))
    return _labels(language)["sentence"].replace("{employee}", str(employee)).replace("{gap}", shown)
