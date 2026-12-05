"""Paper request forms: overtime and lateness/early-leave permission.

Decisions (my-business-hotel-forms-and-scope-additions, Dec 2 2026):
- Overtime request: paper only, not stored; no approve/reject boxes, signatures and dates only (01:06-01:10, 16:34-16:35).
- Permission request: title "استمارة إذن تأخير وانصراف" (14:19), mockup 3, prints filled or blank (00:46, 00:48).
Every label is an approved string from app/i18n.py; the forms carry no wording of their own.
Language rule: the Arabic and Chinese UIs print Arabic + Chinese on one sheet, the English UI English only.
Header rule: transparent logo (added by the print template) + "M.Y. Business Hotel" on every page.
"""
from app.forms_print import HOTEL_AR, Sheet, display_date
from app.i18n import translate_text

HOTEL_NAME = "M.Y. Business Hotel"
OVERTIME_TITLE = "الوقت الإضافي"
PERMISSION_TITLE = "استمارة إذن تأخير وانصراف"

OVERTIME_FIELDS = ("التاريخ", "اسم الموظف", "المسمى الوظيفي", "القسم", "الوقت الإضافي (بالساعات)", "السبب", "ملاحظات")
PERMISSION_FIELDS = ("التاريخ", "اسم الموظف", "المسمى الوظيفي", "القسم", "من", "إلى", "السبب")
# Mockup 3 (chosen Dec 2 00:46: formal, navy band, numbered sections) is a layout, not new wording:
# the numbered sections only group the approved labels, in their approved order, and the signatures
# form the last section. The section numbers are digits, so no label is added.
OVERTIME_GROUPS = (("التاريخ", "اسم الموظف", "المسمى الوظيفي", "القسم"),
                   ("الوقت الإضافي (بالساعات)", "السبب", "ملاحظات"))
PERMISSION_GROUPS = (("التاريخ", "اسم الموظف", "المسمى الوظيفي", "القسم"),
                     ("من", "إلى", "السبب"))
# The label keeps the approved string; the trailing dots are dropped because the sheet draws one
# clean writing line after it (no dots plus line on the same row).
SIGNATURES = ("توقيع الموظف: ........................", "مدير الموارد البشرية")


def _signature_label(text: str, language: str) -> str:
    label = _label(text, language)
    return label.rstrip(". ").rstrip(":").rstrip("：").strip()


# The Arabic title is Mo's approved one; the English and Chinese pages use the approved
# translation-table phrase for the same thing instead of an untranslated Arabic string.
PERMISSION_TITLE_TRANSLATED = "أذونات التأخير والانصراف"


def _label(text: str, language: str) -> str:
    if language == "ar":
        return text
    if text == PERMISSION_TITLE:
        return translate_text(PERMISSION_TITLE_TRANSLATED, language)
    return translate_text(text, language)


def _block(language: str, title: str, labels, values: dict, groups=()) -> dict:
    pair = lambda label: (_label(label, language), values.get(label, ""))
    return dict(lang=language, direction="rtl" if language == "ar" else "ltr",
                title=_label(title, language),
                fields=tuple(pair(label) for label in labels),
                groups=tuple(tuple(pair(label) for label in group) for group in groups),
                signatures=tuple(_signature_label(s, language) for s in SIGNATURES))


def request_sheet(language: str, title: str, labels, values: dict, groups=()) -> Sheet:
    """One sheet: Arabic + Chinese together for the Arabic and Chinese UIs, English alone for the English UI."""
    if language == "en":
        blocks = (_block("en", title, labels, values, groups),)
    else:
        blocks = (_block("ar", title, labels, values, groups), _block("zh", title, labels, values, groups))
    first = blocks[0]
    return Sheet("ar" if language != "en" else "en", first["direction"], HOTEL_AR,
                 first["title"], first["fields"], (), (), first["signatures"], blocks=blocks)


def overtime_sheet(language: str, values: dict | None = None) -> Sheet:
    return request_sheet(language, OVERTIME_TITLE, OVERTIME_FIELDS, values or {}, OVERTIME_GROUPS)


def permission_sheet(language: str, values: dict | None = None) -> Sheet:
    return request_sheet(language, PERMISSION_TITLE, PERMISSION_FIELDS, values or {}, PERMISSION_GROUPS)


def prefill(employee, today: str) -> dict:
    """The employee block a filled form starts from; nothing is stored."""
    return {"التاريخ": display_date(today), "اسم الموظف": employee.full_name,
            "المسمى الوظيفي": employee.position or "", "القسم": ""}
