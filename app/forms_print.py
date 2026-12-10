"""Print sheets for the HR forms: Arabic on the front, Chinese on the back.

The clearance wording is the text of the repository's clearance template (see app/forms_texts.py).
Everything here is pure: no database, no request. Each form becomes two
sheets, one Arabic (front) and one Chinese (back), printed on both sides of
one paper. The Arabic sheet reads right to left; the Chinese sheet left to right.

Provisional wording (writer's text, not from the owner's sample):
  * the Chinese labels of the clearance reasons and signature lines;
  * the whole work-start receipt text, until the owner's sample arrives.
They are marked PROVISIONAL below and in docs/FORMS_SCREENS.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date as _date

from app.forms_clearance import (
    ClearanceDataError,
    ClearanceFormData,
    ClearanceReason,
    _validate,
)
from app.forms_receipt import WorkStartReceiptData
from app.forms_texts import CLEARANCE_AR_PARAGRAPHS, CLEARANCE_ZH_PARAGRAPHS
from app.print_amounts import display_amount_text

_AMOUNT = re.compile(r"^[0-9]{1,10}(\.[0-9]{1,2})?$")
_ISO_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_NATIONAL_ID = re.compile(r"^[0-9A-Za-z]{5,20}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
MAX_TEXT = 120

HOTEL_AR = "M.Y. Business Hotel"
HOTEL_ZH = "M.Y. Business Hotel"   # Mo, 30 Nov 2026: the hotel name stays English on every page in every language.

REASON_LABELS_AR = {
    ClearanceReason.RESIGNATION: "استقالة",
    ClearanceReason.CONTRACT_END: "انتهاء عقد",
    ClearanceReason.TERMINATION: "إنهاء خدمة",
    ClearanceReason.OTHER: "أخرى",
}
# The owner's clearance Word template (app/templates/forms/clearance.docx) carries these four terms verbatim, so they
# are no longer provisional; tests/test_forms_chinese_labels_from_template.py reads the template and fails if one of
# them drifts (Main, 10 Dec 2026: take the Chinese terms from the hotel template when it has them).
REASON_LABELS_ZH = {
    ClearanceReason.RESIGNATION: "辞职",
    ClearanceReason.CONTRACT_END: "合同期满",
    ClearanceReason.TERMINATION: "解除劳动关系",
    ClearanceReason.OTHER: "其他",
}
SIGNATURES_AR = ("اسم الموظف المقر بما فيه", "توقيع الموظف",
                 "توقيع المدير المباشر لاعتماد تسليم جميع العهد", "توقيع الموارد البشرية")
# Verbatim from the same template: 确认人姓名 / 员工签字 / 直属经理签字（确认交还全部物品）/ 人力资源部签字.
SIGNATURES_ZH = ("确认人姓名", "员工签字", "直属经理签字（确认交还全部物品）", "人力资源部签字")


class FormInputError(ValueError):
    """A typed value is unusable; the message is Arabic and safe to show."""


@dataclass(frozen=True)
class Sheet:
    lang: str
    direction: str
    hotel: str
    title: str
    fields: tuple          # ((label, value), ...)
    paragraphs: tuple
    reasons: tuple         # ((label, marked, extra text), ...) or ()
    signatures: tuple
    # Optional: several language blocks on ONE page, each with its own title and fields.
    # None keeps the one-language-per-sheet layout the clearance and receipt forms use.
    blocks: tuple | None = None


@dataclass(frozen=True)
class SingleSheet:
    """One sheet carrying both languages, every statement once (Mo, 28 Nov 2026, through Main 5 Dec 2026 18:34).

    Each row is one field: the Arabic label with the Chinese label beneath it and one writing line. The paragraphs keep
    the approved text and order, each Arabic paragraph followed by its Chinese counterpart. Nothing is repeated per
    language and each party signs once.
    """
    title_ar: str
    title_zh: str
    hotel: str
    rows: tuple          # ((arabic label, chinese label, arabic value, chinese value), ...)
    reasons: tuple       # ((arabic label, chinese label, marked, extra text), ...)
    paragraphs: tuple    # ((arabic paragraph, chinese paragraph), ...)
    signatures: tuple    # ((arabic label, chinese label), ...)
    # The long declaration text, when the owner reads it better as one Arabic block followed by one Chinese block
    # (Mo, through Main 5 Dec 2026 18:46). Each item is ("ar"|"zh", (paragraph, ...)); empty keeps the interleaved pairs.
    body_blocks: tuple = ()


def paired_sheet(ar: Sheet, zh: Sheet) -> SingleSheet:
    """The one sheet built from the two approved language sheets, so no wording, order or value changes."""
    return SingleSheet(
        ar.title, zh.title, ar.hotel,
        tuple((a[0], z[0], a[1], z[1]) for a, z in zip(ar.fields, zh.fields)),
        tuple((a[0], z[0], a[1], a[2]) for a, z in zip(ar.reasons, zh.reasons)),
        tuple((a, z) for a, z in zip(ar.paragraphs, zh.paragraphs)),
        tuple((a, z) for a, z in zip(ar.signatures, zh.signatures)))


def clean_text(value, label: str, required: bool = True) -> str:
    text = (value or "").strip()
    if _CONTROL.search(text):
        raise FormInputError(f"«{label}» يحتوي على أسطر أو رموز تحكم غير مسموحة.")
    if len(text) > MAX_TEXT:
        raise FormInputError(f"«{label}» أطول من {MAX_TEXT} حرفًا.")
    if required and not text:
        raise FormInputError(f"«{label}» مطلوب.")
    return text


def clean_date(value, label: str) -> str:
    text = clean_text(value, label)
    if not _ISO_DATE.match(text):
        raise FormInputError(f"«{label}» بصيغة سنة-شهر-يوم.")
    try:
        _date.fromisoformat(text)
    except ValueError as exc:
        raise FormInputError(f"«{label}» تاريخ غير صحيح.") from exc
    return text


def display_date(iso: str) -> str:
    """The printed form shows DD/MM/YYYY; the stored and validated value stays ISO (Mo through Main, 5 Dec 2026)."""
    try:
        return _date.fromisoformat(iso).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return iso


def clean_amount(value, label: str, allow_empty_zero: bool = False) -> str:
    text = clean_text(value, label, required=not allow_empty_zero)
    if allow_empty_zero and not text:
        return "0"
    if not _AMOUNT.match(text):
        raise FormInputError(f"«{label}» رقم موجب بحد أقصى منزلتين عشريتين.")
    return text


def clean_national_id(value) -> str:
    text = clean_text(value, "الرقم القومي")
    if not _NATIONAL_ID.match(text):
        raise FormInputError("«الرقم القومي» من 5 إلى 20 حرفًا أو رقمًا بلا مسافات.")
    return text


def latin_name_for_the_sheet(employee_name: str, typed: str) -> str:
    """The Latin name a Chinese or English panel prints: what the clerk typed, else the generated spelling.

    Main, 10 Dec 2026: the generator writes the name and the typed box wins over it. Only when there is nothing to
    spell does the sheet stop and ask for the Latin name, because a Chinese panel never prints the Arabic name.
    """
    from app.ar_translit import latin_spelling

    latin = latin_spelling(employee_name, typed)
    if not latin:
        raise FormInputError("املأ الاسم اللاتيني للموظف الأول، وبعدها اطبع النموذج.")
    return latin


def parse_clearance(form) -> ClearanceFormData:
    try:
        reason = ClearanceReason(form.get("reason", ""))
    except ValueError as exc:
        raise FormInputError("اختر سبب انتهاء الخدمة.") from exc
    employee_name = clean_text(form.get("employee_name"), "اسم الموظف")
    data = ClearanceFormData(
        date=clean_date(form.get("date"), "التاريخ"),
        employee_name=employee_name,
        job_title=clean_text(form.get("job_title"), "المسمى الوظيفي"),
        national_id=clean_national_id(form.get("national_id")),
        reason=reason,
        reason_other=clean_text(form.get("reason_other"), "سبب آخر", required=False),
        advance_deduction=clean_amount(form.get("advance_deduction"), "السلفة المخصومة", allow_empty_zero=True),
        basic_salary=clean_amount(form.get("basic_salary"), "الراتب الأساسي"),
        amount_received=clean_amount(form.get("amount_received"), "المبلغ المستلم"),
        employee_name_latin=latin_name_for_the_sheet(
            employee_name, clean_text(form.get("employee_name_latin"), "الاسم بالإنجليزية", required=False)),
        job_title_zh=clean_text(form.get("job_title_zh"), "المسمى بالصينية", required=False),
    )
    try:
        _validate(data)
    except ClearanceDataError as exc:
        raise FormInputError(str(exc)) from exc
    return data


def parse_receipt(form) -> WorkStartReceiptData:
    receipt_name = clean_text(form.get("employee_name"), "اسم الموظف")
    return WorkStartReceiptData(
        date=clean_date(form.get("date"), "التاريخ"),
        employee_name=receipt_name,
        # The Chinese block prints the Latin name; the screen has no box for it, so the generator writes it here and
        # the block is never a dash on an employee whose name can be spelled (Main, 10 Dec 2026).
        employee_name_latin=latin_name_for_the_sheet(receipt_name, ""),
        job_title=clean_text(form.get("job_title"), "المسمى الوظيفي"),
        national_id=clean_national_id(form.get("national_id")),
        start_date=clean_date(form.get("start_date"), "تاريخ مباشرة العمل"),
        job_title_zh=clean_text(form.get("job_title_zh"), "المسمى بالصينية", required=False),
    )


def clearance_sheets(data: ClearanceFormData) -> tuple[Sheet, Sheet]:
    _validate(data)
    # The sheet prints whole pounds; the stored form keeps the piastres that were typed (Mo, 6 Dec 2026 via Main).
    amounts = {"advance": display_amount_text(data.advance_deduction) or "0",
               "basic": display_amount_text(data.basic_salary),
               "received": display_amount_text(data.amount_received)}

    def fill(paragraph: str) -> str:
        for key, value in amounts.items():
            paragraph = paragraph.replace("{" + key + "}", value)
        return paragraph

    def reasons(labels):
        return tuple((labels[r], "X" if r is data.reason else "", other if r is ClearanceReason.OTHER else "")
                     for r in ClearanceReason)

    other = data.reason_other.strip() if data.reason is ClearanceReason.OTHER else ""
    ar = Sheet(
        "ar", "rtl", HOTEL_AR, "نموذج إخلاء طرف موظف",
        (("التاريخ", display_date(data.date)), ("اسم الموظف", data.employee_name.strip()),
         ("المسمى الوظيفي", data.job_title.strip()), ("الرقم القومي / رقم الجواز", data.national_id.strip())),
        tuple(fill(p) for p in CLEARANCE_AR_PARAGRAPHS),
        reasons(REASON_LABELS_AR),
        SIGNATURES_AR)
    zh = Sheet(
        "zh", "ltr", HOTEL_ZH, "员工离职清算表",
        # The Chinese panel prints Chinese: a blank Latin name or Chinese title leaves a neutral dash rather than
        # falling back to the Arabic string (Main, 7 Dec 2026, batch 50 item 5; item Z2 fixed the Word path).
        (("日期", display_date(data.date)), ("员工姓名", (data.employee_name_latin.strip() or "—")),
         ("职位", (data.job_title_zh.strip() or "—")), ("身份证/护照号", data.national_id.strip())),
        tuple(fill(p) for p in CLEARANCE_ZH_PARAGRAPHS),
        reasons(REASON_LABELS_ZH),
        SIGNATURES_ZH)
    return ar, zh


BLANK_LINE = "." * 46
# A blank that sits inside a sentence stays short so it cannot wrap onto a line of its own
# (Mo through Main, 5 Dec 2026: the long runs read as broken lines).
INLINE_BLANK = "." * 18


def blank_clearance_sheets() -> tuple[Sheet, Sheet]:
    """The clearance form printed empty for hand filling.

    Decided Dec 2 2026 01:02-01:03 ("blank printing of clearance ... to be added; they refused empty
    fields"). The wording is the approved text with every value replaced by a writing line, and the
    reason boxes left unmarked.
    """
    amounts = {"advance": INLINE_BLANK, "basic": INLINE_BLANK, "received": INLINE_BLANK}

    def fill(paragraph: str) -> str:
        for key, value in amounts.items():
            paragraph = paragraph.replace("{" + key + "}", value)
        return paragraph

    def reasons(labels):
        return tuple((labels[r], "", "") for r in ClearanceReason)

    ar = Sheet("ar", "rtl", HOTEL_AR, "نموذج إخلاء طرف موظف",
               (("التاريخ", BLANK_LINE), ("اسم الموظف", BLANK_LINE), ("المسمى الوظيفي", BLANK_LINE),
                ("الرقم القومي / رقم الجواز", BLANK_LINE)),
               tuple(fill(p) for p in CLEARANCE_AR_PARAGRAPHS), reasons(REASON_LABELS_AR), SIGNATURES_AR)
    zh = Sheet("zh", "ltr", HOTEL_ZH, "员工离职清算表",
               (("日期", BLANK_LINE), ("员工姓名", BLANK_LINE), ("职位", BLANK_LINE), ("身份证/护照号", BLANK_LINE)),
               tuple(fill(p) for p in CLEARANCE_ZH_PARAGRAPHS), reasons(REASON_LABELS_ZH), SIGNATURES_ZH)
    return ar, zh


# PROVISIONAL receipt wording: written by the builder, replace with the owner's sample text.
def receipt_sheets(data: WorkStartReceiptData) -> tuple[Sheet, Sheet]:
    from app.forms_receipt import receipt_values
    v = receipt_values(data)
    # The Chinese block carries the Chinese job title when one is supplied, never the Arabic string (Main, 7 Dec 2026,
    # item AA). The docx template keeps its own placeholder set, so this stays on the print sheet.
    zh_job_title = (getattr(data, "job_title_zh", "") or "").strip() or "—"
    ar = Sheet(
        "ar", "rtl", HOTEL_AR, "نموذج استلام عمل",
        (("التاريخ", display_date(v["date"])), ("اسم الموظف", v["employee_name"]),
         ("المسمى الوظيفي", v["job_title"]), ("الرقم القومي", v["national_id"])),
        (f"أقر أنا الموقع أدناه بأنني باشرت العمل في الفندق بتاريخ {display_date(v['start_date'])} على الوظيفة المذكورة أعلاه.",),
        (), ("توقيع الموظف", "توقيع المدير المباشر", "توقيع الموارد البشرية"))
    zh = Sheet(
        "zh", "ltr", HOTEL_ZH, "员工到岗确认表",
        # receipt_values already turns a blank Latin name into "—", so the Chinese block never falls back to Arabic.
        (("日期", display_date(v["date"])), ("员工姓名", v["employee_name_latin"]),
         ("职位", zh_job_title), ("身份证/护照号", v["national_id"])),
        (f"本人，即下方签署人，确认已于 {display_date(v['start_date'])} 在酒店就上述职位开始工作。",),
        (), ("员工签字", "直属经理签字", "人力资源部签字"))
    return ar, zh


def _declaration_blocks(ar: Sheet, zh: Sheet) -> tuple:
    """The declaration text as one Arabic block then one Chinese block, the same paragraphs in the same order, with the
    separator drawn by the page between the two (Mo, through Main 5 Dec 2026 18:46). A sheet with a single sentence
    keeps the interleaved pair, so the receipt is unchanged."""
    if len(ar.paragraphs) < 2 and len(zh.paragraphs) < 2:
        return ()
    return (("ar", tuple(ar.paragraphs)), ("zh", tuple(zh.paragraphs)))


def clearance_single_sheet(data: ClearanceFormData) -> SingleSheet:
    ar, zh = clearance_sheets(data)
    return replace(paired_sheet(ar, zh), body_blocks=_declaration_blocks(ar, zh))


def blank_clearance_single_sheet() -> SingleSheet:
    ar, zh = blank_clearance_sheets()
    return replace(paired_sheet(ar, zh), body_blocks=_declaration_blocks(ar, zh))


def receipt_single_sheet(data: WorkStartReceiptData) -> SingleSheet:
    ar, zh = receipt_sheets(data)
    return replace(paired_sheet(ar, zh), body_blocks=_declaration_blocks(ar, zh))
