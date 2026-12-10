"""Employee clearance form (نموذج إخلاء طرف موظف) rendering, item 9ب.

Builds the clearance Word document from the template that matches the
owner's approved sample layout (one combined Arabic + Chinese document).
This module is the backend only: it turns validated form data into the
filled .docx bytes. The screens that collect this data are added separately
after their mockups are approved.

All values are plain display strings: amounts are shown exactly as HR types
them, and the chosen end-of-service reason is marked with an "X" between its
parentheses, as in the paper form.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from app import form_engine
from app.print_amounts import display_amount_text

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "forms" / "clearance.docx"

_REASON_MARK = "X"
_UNSAFE_FILENAME = re.compile(r'[/\\:*?"<>|]')


class ClearanceDataError(ValueError):
    """The clearance form data is incomplete or inconsistent."""


class ClearanceReason(str, Enum):
    RESIGNATION = "resignation"
    CONTRACT_END = "contract_end"
    TERMINATION = "termination"
    OTHER = "other"


@dataclass(frozen=True)
class ClearanceFormData:
    date: str
    employee_name: str
    job_title: str
    national_id: str
    reason: ClearanceReason
    reason_other: str = ""
    advance_deduction: str = "0"
    basic_salary: str = ""
    amount_received: str = ""
    # The Chinese sheet prints the employee's name and title in Latin/Chinese, never the Arabic
    # (Mo's rule: every page is one language; the payslip does the same through the latin snapshot).
    employee_name_latin: str = ""
    job_title_zh: str = ""


# The server refuses a value past what the screen's own box allows. Nothing checked it before, so a value posted past
# the box reached the sheet (review item FORMS-4). The limits are the template's own maxlength values - the screen and
# the server must agree, and the server must never refuse something the screen lets a clerk type
# (templates/forms_clearance.html: 120 for the names and the other-reason text, 20 for the national id, 13 for the
# three amounts).
# source: none for the numbers - they are copied from the screen, not decided here.
#
# OPEN: one page is NOT guaranteed at these lengths. Measured by rendering the Word sheet: with all five long text
# fields at 60 characters at once it is one page, at 80 it is two, and job_title_zh alone breaks at 120. Holding the
# screen's 120 on one page is a layout change to a printed sheet, which needs a mockup for the owner first; until then
# this guard stops a paste, and the sheet's own one-page refusal (forms_single_print.html) is what catches the rest.
# The three long fields other than the names stop at 70: rendered here, all five long fields at 70 together stay on one
# page, while the same five at 75 make two (Main, 10 Dec 2026, measured by rendering this template). The two name boxes
# keep the screen's 120 because each of them alone at 120 is one page.
_TEXT_FIELDS = {
    "اسم الموظف": ("employee_name", 120),
    "المسمى الوظيفي": ("job_title", 70),
    "الرقم القومي": ("national_id", 20),
    "اسم الموظف بالحروف اللاتينية": ("employee_name_latin", 120),
    "المسمى الوظيفي بالصينية": ("job_title_zh", 70),
    "نص سبب انتهاء الخدمة": ("reason_other", 70),
    "السلفة المخصومة": ("advance_deduction", 13),
    "الراتب الأساسي": ("basic_salary", 13),
    "المبلغ المستلم": ("amount_received", 13),
}


def _validate(data: ClearanceFormData) -> None:
    required = {
        "التاريخ": data.date,
        "اسم الموظف": data.employee_name,
        "المسمى الوظيفي": data.job_title,
        "الرقم القومي": data.national_id,
        "الراتب الأساسي": data.basic_salary,
        "المبلغ المستلم": data.amount_received,
    }
    missing = [label for label, value in required.items() if not value.strip()]
    if missing:
        raise ClearanceDataError("بيانات نموذج إخلاء الطرف ناقصة: " + "، ".join(missing))
    if data.reason is ClearanceReason.OTHER and not data.reason_other.strip():
        raise ClearanceDataError("سبب انتهاء الخدمة «أخرى» يحتاج نصًا توضيحيًا.")
    # The two fields filled from the employee record are not on the screen: a clerk who sees "employee_name_latin" in a
    # refusal has nothing to fix. They report the Arabic field the clerk does see (FORMS-4, Main 10 Dec 2026).
    hidden_to_visible = {"employee_name_latin": "اسم الموظف", "job_title_zh": "المسمى الوظيفي"}
    too_long = list(dict.fromkeys(
        f"{hidden_to_visible.get(attribute, label)} (حده {limit} حرفًا)"
        for label, (attribute, limit) in _TEXT_FIELDS.items()
        if len((getattr(data, attribute) or "").strip()) > limit))
    if too_long:
        raise ClearanceDataError("هذه الحقول أطول من المسموح، والورقة لن تبقى في صفحة واحدة: " + "، ".join(too_long))


def clearance_values(data: ClearanceFormData) -> dict[str, str]:
    """Map validated form data onto the template's placeholder values."""
    _validate(data)
    from app.forms_print import display_date
    return {
        "date": display_date(data.date.strip()),
        "employee_name": data.employee_name.strip(),
        "job_title": data.job_title.strip(),
        # A blank optional field leaves a neutral dash in the Chinese panel: falling back to the Arabic name or title
        # put Arabic letters in front of a Chinese reader (Main, 7 Dec 2026, item Z2).
        "employee_name_latin": data.employee_name_latin.strip() or "—",
        "job_title_zh": data.job_title_zh.strip() or "—",
        "national_id": data.national_id.strip(),
        "reason_resignation": _REASON_MARK if data.reason is ClearanceReason.RESIGNATION else "",
        "reason_contract_end": _REASON_MARK if data.reason is ClearanceReason.CONTRACT_END else "",
        "reason_termination": _REASON_MARK if data.reason is ClearanceReason.TERMINATION else "",
        "reason_other": data.reason_other.strip() if data.reason is ClearanceReason.OTHER else "",
        # Whole pounds on the printed sheet, piastres kept in the stored form (Mo, 6 Dec 2026 via Main).
        "advance_deduction": display_amount_text(data.advance_deduction) or "0",
        "basic_salary": display_amount_text(data.basic_salary),
        "amount_received": display_amount_text(data.amount_received),
    }


# The browser sheet refuses a second page in the page itself (FORMS-5). The Word file had no check at all, so a
# clearance that came out two pages was handed to the employee without a word. LibreOffice is not on the hotel laptop,
# so the guard cannot count pages: it holds the budget measured here by rendering this template. The two name boxes hold
# 90 characters each together with the other three at their 70 and stay on one page; 100 in each name box makes two
# pages even when the other three are empty, so the names and the rest carry separate budgets (Main, 10 Dec 2026).
NAME_CHARACTER_BUDGET = 180
TEXT_CHARACTER_BUDGET = 210


def _docx_page_budget(data: ClearanceFormData) -> None:
    """Refuse a Word sheet that will not stay on one page, in the words of the clerk who has to shorten it."""
    names = len(data.employee_name.strip()) + len(data.employee_name_latin.strip())
    texts = len(data.job_title.strip()) + len(data.job_title_zh.strip()) + len(data.reason_other.strip())
    if names <= NAME_CHARACTER_BUDGET and texts <= TEXT_CHARACTER_BUDGET:
        return
    raise ClearanceDataError(
        "الورقة لن تبقى في صفحة واحدة: اسم الموظف واسمه بالحروف اللاتينية معًا حدهما "
        f"{NAME_CHARACTER_BUDGET} حرفًا، والمسمى الوظيفي ومسماه بالصينية ونص سبب «أخرى» معًا حدهم "
        f"{TEXT_CHARACTER_BUDGET} حرفًا. قصّر النصوص ثم أعد المحاولة.")


def render_clearance_docx(
    data: ClearanceFormData, template_path: Path = TEMPLATE_PATH
) -> bytes:
    """Render the clearance form as a filled .docx ready for download/print."""
    # The field's own limit is the more specific sentence, so it is said before the page budget.
    _validate(data)
    _docx_page_budget(data)
    template_bytes = Path(template_path).read_bytes()
    return form_engine.fill_template(template_bytes, clearance_values(data))


def clearance_filename(data: ClearanceFormData) -> str:
    """Suggested download filename, e.g. «إخلاء طرف - اسم الموظف.docx»."""
    name = _UNSAFE_FILENAME.sub("-", data.employee_name.strip()) or "موظف"
    return f"إخلاء طرف - {name}.docx"


def dummy_clearance_data() -> ClearanceFormData:
    """Obviously fake sample data for tests and mockups; never real data."""
    return ClearanceFormData(
        date="2026-01-01",
        employee_name="موظف تجريبي",
        job_title="وظيفة تجريبية",
        national_id="00000000000000",
        reason=ClearanceReason.RESIGNATION,
        advance_deduction="0",
        basic_salary="1000",
        amount_received="1000",
    )
