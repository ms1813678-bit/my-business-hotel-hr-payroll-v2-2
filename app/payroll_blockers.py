"""Refusals a payroll page must show with their own reason code and their own parameters.

A bare ValueError reaches the route, matches none of the generic patterns, and the page then tells HR the wrong
thing: a mid-month daily-hours change was reported as "attendance not approved or the month already exists", and an
absence figure the month cannot hold was reported the same way (reviewer3 findings PAYROLL-2 and PAYROLL-4, 7 Dec
2026). Each refusal here carries a code and the facts the sentence needs, and the route forwards them untouched.
"""
from __future__ import annotations

from urllib.parse import urlencode

from app.ar_translit import ui_person_name


class PayrollBlocked(ValueError):
    """A refusal with its own reason code and the parameters its sentence prints."""

    code = "blocked"

    def __init__(self, message: str = "", **params: object) -> None:
        self.params = {key: value for key, value in params.items() if value is not None}
        super().__init__(message or self.code)

    def query(self) -> str:
        """The redirect query: the reason code plus the facts the page prints."""
        return urlencode({"error": self.code, **{key: str(value) for key, value in self.params.items()}})


class MidMonthHoursChange(PayrollBlocked):
    """Daily hours changed inside the month, which no recorded HR policy covers."""

    code = "midmonth_hours"


class AbsenceDaysOverLimit(PayrollBlocked):
    """Absence days larger than the month has days, which the recompute would refuse later and less clearly."""

    code = "absence_over_limit"


class AbsenceNotWholeDays(PayrollBlocked):
    """A fractional absence figure, which the recorded rule does not allow: absence is whole days only."""

    code = "absence_not_whole"


class EmployeeHistoryInconsistent(PayrollBlocked):
    """The employee's stored value and their latest recorded change disagree, so the month's opening rate is unknown.

    Before this code existed the refusal reached the payroll screen as the unmapped code '1', which reads "call the
    technician" instead of telling the manager to reconcile the change history (review item 4, 16 Dec 2026).
    """

    code = "salary_history_inconsistent"


# The owner approved both sentences in all three languages (Mo, 7 Dec 2026). They are built here, not in
# the template, so a page carries one language only and no authored Arabic sits in a template waiting to be translated.
_REFUSALS = {
    "salary_history_inconsistent": {
        "ar": ("لا يمكن إنشاء مسير الرواتب: سجل تغييرات الراتب للموظف {employee} ({emp_code}) غير متسق — القيمة "
               "المسجلة في ملفه مش مطابقة لآخر تغيير مسجّل. راجع سجل التغييرات (تاريخ السريان والقيمة القديمة "
               "والجديدة) وصحّحه، وبعدين ابني الكشف تاني."),
        "en": ("The payroll run cannot be created: {employee} ({emp_code}) has an inconsistent salary change history - "
               "the value stored in the employee record does not match the latest recorded change. Review the change "
               "history (effective date, old and new value), correct it, then build the sheet again."),
        "zh": ("无法创建工资批次：{employee}（{emp_code}）的薪资变更记录不一致——员工档案中的金额与最新记录的变更不符。"
               "请检查变更记录（生效日期、旧值与新值）并修正后重新生成工资表。"),
    },
    "midmonth_hours": {
        "ar": ("لا يمكن إنشاء مسير الرواتب: الموظف {employee} ({emp_code}) لديه تغيير في ساعات العمل اليومية ساري "
               "من {date}. انقل تاريخ التغيير إلى أول الشهر، أو سجّل التغيير من الشهر التالي."),
        "en": ("The payroll run cannot be created: {employee} ({emp_code}) has a daily-hours change effective {date}. "
               "Move the change to the first day of the month, or record it from the next month."),
        "zh": ("无法创建工资批次：{employee}（{emp_code}）的每日工时变更自 {date} 起生效。"
               "请将变更日期改为当月第一天，或从下个月开始记录该变更。"),
    },
    "absence_not_whole": {
        "ar": ("لم تُحفظ أيام الغياب: الموظف {employee} لديه {entered} يومًا. أيام الغياب تُسجَّل بأيام كاملة فقط "
               "بلا كسر، فأدخل عددًا صحيحًا."),
        "en": ("Absence days were not saved: {employee} was given {entered} days. Absence is recorded in whole days "
               "only, with no fraction; enter a whole number."),
        "zh": ("未保存缺勤天数：{employee} 输入了 {entered} 天。缺勤只按整天记录，不能有小数，请输入整数天数。"),
    },
    "allowance_ceiling": {
        "ar": ("إجمالي هذا الشهر أكبر من أقصى مبلغ يقبله البرنامج. الخانة اللي فوق الحد: {field} — {amount}. "
               "راجع البدلات والراتب قبل إنشاء المسير."),
        "en": ("This month's total is above the largest amount the program accepts. The cell over the limit: "
               "{field} — {amount}. Review the allowances and the salary before creating the run."),
        "zh": ("本月合计超过程序允许的最大金额。超出上限的项目：{field} — {amount}。请在创建工资单前核对补贴和工资。"),
    },
    "absence_over_limit": {
        "ar": ("لم تُحفظ أيام الغياب: الموظف {employee} لديه أيام غياب أكثر من أيام الشهر. هذا الشهر {limit} يومًا "
               "فقط، فأدخل رقمًا لا يتجاوزها."),
        "en": ("Absence days were not saved: {employee} has more absence days than the month holds. This month has "
               "{limit} days; enter a number up to that."),
        "zh": ("未保存缺勤天数：{employee} 的缺勤天数超过当月天数。本月共 {limit} 天，请输入不超过该数的天数。"),
    },
}


# The money fields a payroll row can refuse on, named the way each page names them. The exception carries the column
# name (base_salary); a cashier reads «الراتب الأساسي». Same wording as the allowances page's own labels.
_MONEY_FIELDS = {
    "base_salary": {"ar": "الراتب الأساسي", "en": "the basic salary", "zh": "基本工资"},
    "attendance_bonus": {"ar": "مكافأة الحضور", "en": "the attendance bonus", "zh": "出勤奖金"},
    "performance_bonus": {"ar": "مكافأة الأداء", "en": "the performance bonus", "zh": "绩效奖金"},
    "occupancy_bonus": {"ar": "مكافأة الإشغال", "en": "the occupancy bonus", "zh": "入住率奖金"},
    "overtime_amount": {"ar": "قيمة الوقت الإضافي", "en": "the overtime amount", "zh": "加班金额"},
    "other_bonus": {"ar": "إضافات أخرى", "en": "other additions", "zh": "其他增加项"},
    "staff_reward_amount": {"ar": "مكافآت إدارية", "en": "the staff reward", "zh": "管理奖金"},
    "absence_deduction": {"ar": "خصم الغياب", "en": "the absence deduction", "zh": "缺勤扣款"},
    "carried_out_amount": {"ar": "المبلغ المرحَّل", "en": "the carried amount", "zh": "结转金额"},
    "net_pay": {"ar": "صافي الراتب", "en": "the net pay", "zh": "实发工资"},
}


def refusal_message(error, params, language: str = "ar") -> str:
    """The approved refusal sentence in the page's language, or an empty string for any other error code."""
    texts = _REFUSALS.get(error or "")
    if not texts:
        return ""
    # `params.get(key) or ""` turned a limit of zero into an empty string in the refusal sentence, so the page said
    # "the limit is" and nothing (review, 16 Dec 2026). A value is a value; only a missing one is blank.
    values = {key: ("" if params.get(key) is None else str(params.get(key)))
              for key in ("employee", "emp_code", "date", "limit", "entered", "amount")}
    field = str(params.get("field") or "")
    values["field"] = _MONEY_FIELDS.get(field, {}).get(language, field)
    # The page speaks one language (11 Dec 2026): an Arabic name inside the Chinese or English sentence is the same
    # defect as an Arabic block inside a Chinese document. Spelled by the resolver the documents use, and a refusal
    # never stops, so a name with nothing to spell prints as it is stored.
    values["employee"] = ui_person_name(values["employee"], language, params.get("employee_latin"))
    return texts.get(language, texts["ar"]).format(**values)
