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


def render_clearance_docx(
    data: ClearanceFormData, template_path: Path = TEMPLATE_PATH
) -> bytes:
    """Render the clearance form as a filled .docx ready for download/print."""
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
