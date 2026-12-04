"""A hire date after today is rejected with a clear message (Mo, 5 Dec 2026 00:38, through Main, option 1).

One rule for every write path that takes a hire date: the employee form, the AI create/rehire plans and the rehire form.
The wording is Mo's, approved 5 Dec 2026 00:40 in all three languages. The app's form and AI errors are Arabic today, so
the Arabic text is the one raised; the English and Chinese texts are kept here so the same sentence travels with the rule.
"""
from datetime import date

from app.open_month import today_cairo

HIRE_DATE_IN_FUTURE = {
    "ar": "تاريخ التعيين لا يمكن أن يكون بعد تاريخ اليوم. أدخل تاريخ اليوم أو تاريخًا قبله.",
    "en": "The hire date cannot be later than today. Enter today or an earlier date.",
    "zh": "入职日期不能晚于今天。请输入今天或更早的日期。",
}


class HireDateInFuture(ValueError):
    """Raised with Mo's approved message so every caller shows the same sentence."""

    def __init__(self, language: str = "ar"):
        self.language = language
        super().__init__(HIRE_DATE_IN_FUTURE.get(language, HIRE_DATE_IN_FUTURE["ar"]))


def check_hire_date(value: date, today: date | None = None, language: str = "ar") -> date:
    """Return the hire date unchanged, or raise HireDateInFuture when it is later than today in Cairo."""
    if value is None:
        return value
    if value > (today if today is not None else today_cairo()):
        raise HireDateInFuture(language)
    return value
