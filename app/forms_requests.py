"""Paper request forms: overtime, lateness/early-leave permission and leave request.

Decisions (my-business-hotel-forms-and-scope-additions, Dec 2 2026):
- Overtime request: paper only, not stored; no approve/reject boxes, signatures and dates only (01:06-01:10, 16:34-16:35).
- Permission request: title "استمارة إذن تأخير وانصراف" (14:19), mockup 3, prints filled or blank (00:46, 00:48).
- Leave request: the permission form's style, blank or filled; return date = day after the last leave day; a draft prints
  the balance before and after at request time (00:47-00:48, 16:35).
Layout rule (Mo, 5 Dec 2026, relayed by Main 15:42): ONE sheet per form with ONE set of fields, never a per-language copy.
Every field carries its Arabic label with the Chinese label under it in smaller type and one writing line; a choice is a row
of tick boxes with the Arabic and Chinese name beside each box. The Arabic and Chinese UIs print that sheet; the English UI
prints the same sheet in English only (Mo, 5 Dec 2026 18:36, "the English UI prints the form in English").
Every label is an approved string from app/i18n.py; the forms carry no wording of their own.
Header rule: transparent logo (added by the print template) + "M.Y. Business Hotel" on every page.
"""
from dataclasses import dataclass
from datetime import timedelta

from app.forms_print import HOTEL_AR, display_date
from app.i18n import translate_text

HOTEL_NAME = "M.Y. Business Hotel"
OVERTIME_TITLE = "الوقت الإضافي"
PERMISSION_TITLE = "استمارة إذن تأخير وانصراف"
LEAVE_TITLE = "استمارة طلب إجازة"

# Mockup 3 (chosen Dec 2 00:46: formal, navy band, numbered sections) is a layout, not new wording: the numbered
# sections only group the approved labels in their approved order and the signatures form the last section. Labels on
# one inner tuple share a line (two per line at most).
EMPLOYEE_ROWS = (("التاريخ", "اسم الموظف"), ("المسمى الوظيفي", "القسم"))
OVERTIME_SECTIONS = (EMPLOYEE_ROWS, (("الوقت الإضافي (بالساعات)",), ("السبب",), ("ملاحظات",)))
PERMISSION_SECTIONS = (EMPLOYEE_ROWS, (("من", "إلى"), ("السبب",)))
LEAVE_TYPE_LABEL = "نوع الإجازة"
# FORMS-2 (9 Dec 2026): the leave form printed the calendar days under one label while the balance was deducted by the
# charged days, so a request covering a weekend showed a number the balance never used. Both are printed, each under its
# own label, and the balance stays on the charged days.
CALENDAR_DAYS_LABEL = "أيام تقويمية"
CHARGED_DAYS_LABEL = "أيام محتسبة"
LEAVE_SECTIONS = (EMPLOYEE_ROWS,
                  ((LEAVE_TYPE_LABEL,), ("من تاريخ", "إلى تاريخ"), (CALENDAR_DAYS_LABEL, CHARGED_DAYS_LABEL),
                   ("تاريخ العودة",)),
                  (("الرصيد قبل الطلب", "الرصيد بعد الطلب"), ("السبب",)))
# The label keeps the approved string; the sheet draws one clean writing line after it.
SIGNATURES = ("توقيع الموظف", "مدير الموارد البشرية")

# English sheet only (Mo, 5 Dec 2026, through Main 18:41): the catalog's "إلى" reads "to" and would print as a field
# label, and the overtime title needs the same "Request Form" ending as the other three. Both stay in this module so the
# shared catalog is not touched.
ENGLISH_LABELS = {"إلى": "To"}
ENGLISH_TITLES = {"الوقت الإضافي": "Overtime Request Form"}
# Fields that carry a date: the English sheet prints them as 05 Dec 2026 so 05/12 cannot be read as 12 May.
DATE_LABELS = frozenset({"التاريخ", "من تاريخ", "إلى تاريخ", "تاريخ العودة"})
_ENGLISH_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def english_date(value: str) -> str:
    """The printed English date for a dd/mm/yyyy value; anything else is left as it is."""
    try:
        day, month, year = (int(part) for part in value.split("/"))
        return f"{day:02d} {_ENGLISH_MONTHS[month - 1]} {year}"
    except (AttributeError, ValueError, IndexError):
        return value


@dataclass(frozen=True)
class Item:
    ar: str
    zh: str
    en: str
    value: str = ""
    options: tuple = ()          # a choice: ((arabic, chinese, english, ticked), ...)
    value_en: str = ""           # the English sheet's own value (the date format), when it differs

    @property
    def is_choice(self) -> bool:
        return bool(self.options)


@dataclass(frozen=True)
class RequestForm:
    title_ar: str
    title_zh: str
    title_en: str
    hotel: str
    sections: tuple              # sections of rows of Items
    signatures: tuple            # ((arabic, chinese, english), ...)


def _zh(text: str) -> str:
    """The approved Chinese for an Arabic label; empty when none is approved (the sheet then shows Arabic only)."""
    found = translate_text(text, "zh")
    return "" if found == text else found


def _en(text: str) -> str:
    """The approved English for an Arabic label; the Arabic itself only when no English is approved (pinned by a test)."""
    return ENGLISH_LABELS.get(text) or translate_text(text, "en")


def request_form(title: str, sections, values: dict | None = None, choices: dict | None = None) -> RequestForm:
    """One sheet, one field set. values: label -> text; choices: label -> ((arabic, chinese, english, ticked), ...)."""
    values, choices = values or {}, choices or {}

    def item(label):
        value = values.get(label, "")
        value_en = english_date(value) if label in DATE_LABELS and value else ""
        return Item(label, _zh(label), _en(label), value, tuple(choices.get(label, ())), value_en)

    return RequestForm(title, _zh(title), ENGLISH_TITLES.get(title) or _en(title), HOTEL_AR,
                       tuple(tuple(tuple(item(label) for label in row) for row in section) for section in sections),
                       tuple((label, _zh(label), _en(label)) for label in SIGNATURES))


def overtime_form(values: dict | None = None) -> RequestForm:
    return request_form(OVERTIME_TITLE, OVERTIME_SECTIONS, values)


def permission_form(values: dict | None = None) -> RequestForm:
    return request_form(PERMISSION_TITLE, PERMISSION_SECTIONS, values)


def leave_form(values: dict | None = None, leave_types=(), selected: str | None = None) -> RequestForm:
    """leave_types: active LeaveType rows in display order; selected: the Arabic name of the ticked one (filled form)."""
    options = tuple((t.name_ar, (t.name_zh or "").strip() or _zh(t.name_ar),
                     (getattr(t, "name_en", "") or "").strip() or _en(t.name_ar), t.name_ar == selected)
                    for t in leave_types)
    return request_form(LEAVE_TITLE, LEAVE_SECTIONS, values, {LEAVE_TYPE_LABEL: options})


def _days(value) -> str:
    """Exact ledger days shown with at most two decimals (the ledger's own display rule), no trailing zeros."""
    from app.leave_exact_amount import display_days
    text = display_days(value)
    return text.rstrip("0").rstrip(".") if "." in text else text


def leave_values(employee, record, leave_type, balance_before, today: str, language: str = "ar") -> dict:
    """The filled leave form from a draft leave record. Nothing is stored.

    The return date is the day after the last leave day (no rest day skipped). The balance before is the ledger
    balance now and after is before minus the charged days; both stay blank for unpaid or untracked leave.
    """
    values = prefill(employee, today, language)
    values.update({
        "من تاريخ": display_date(record.start_date.isoformat()),
        "إلى تاريخ": display_date(record.end_date.isoformat()),
        CALENDAR_DAYS_LABEL: str(record.calendar_days),
        CHARGED_DAYS_LABEL: _days(record.charged_days),
        "تاريخ العودة": display_date((record.end_date + timedelta(days=1)).isoformat()),
        "السبب": record.reason or ""})
    if leave_type.is_paid and leave_type.tracks_balance and balance_before is not None:
        from app.leave_exact_amount import exact_negate, exact_sum
        values["الرصيد قبل الطلب"] = _days(balance_before)
        values["الرصيد بعد الطلب"] = _days(exact_sum([balance_before, exact_negate(record.charged_days)]))
    return values


def prefill(employee, today: str, language: str = "ar") -> dict:
    """The employee block a filled form starts from; nothing is stored.

    The name, job title and department follow the sheet's language: the Arabic sheet shows the Arabic name, the English
    and Chinese sheets the Latin spelling, generated when HR stored none (Mo, 1 Dec 2026 12:59:16,
    wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVCOUY3NjYyNDY2NzQyQ0FCMjMzNzM1NjgyOTRCOUA: the name is entered in Arabic and
    the English is generated; `app.localized_names.employee_name` is the one function that decides).
    The department was printing empty on every filled form; it now comes from the employee's own department.
    """
    from app.localized_names import department_name, employee_name, employee_position
    return {"التاريخ": display_date(today), "اسم الموظف": employee_name(employee, language),
            "المسمى الوظيفي": employee_position(employee, language),
            "القسم": department_name(getattr(employee, "department", None), language)}
