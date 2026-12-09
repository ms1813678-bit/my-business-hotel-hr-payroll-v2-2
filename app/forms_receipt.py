"""Work-start receipt (استلام عمل) rendering, item 9أ.

The Word template app/templates/forms/work_start_receipt.docx exists now (Arabic front, Chinese back, transparent logo
on each sheet). LABELLED DEFAULT: its wording is the PROVISIONAL receipt text of app/forms_print.py receipt_sheets,
not the owner's sample, and it is generated from that text by scripts/build_work_start_receipt_template.py.
Served by GET /employees/{employee_id}/work-start-receipt.docx in app/main.py (item 8ج), filled from the employee
record; the stateless screen GET /forms/receipt still prints only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app import form_engine

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "forms" / "work_start_receipt.docx"

_UNSAFE_FILENAME = re.compile(r'[/\\:*?"<>|]')


class ReceiptTemplateMissing(RuntimeError):
    """The work-start receipt template has not been supplied yet."""


@dataclass(frozen=True)
class WorkStartReceiptData:
    date: str
    employee_name: str
    job_title: str
    national_id: str
    start_date: str
    # The Chinese section prints the Latin name, never the Arabic (Mo's rule: every page is one language); the
    # clearance does the same through employee_name_latin (Main, 6 Dec 2026).
    employee_name_latin: str = ""
    # The Chinese section prints the Chinese job title when one is supplied, never the Arabic (Main, 7 Dec 2026,
    # item AA). Nothing in the UI fills it today, so the block shows a neutral dash instead of Arabic letters.
    job_title_zh: str = ""


def receipt_values(data: WorkStartReceiptData) -> dict[str, str]:
    from app.forms_print import display_date
    values = {
        "date": display_date(data.date.strip()),
        "employee_name": data.employee_name.strip(),
        # The Chinese section prints the Latin name or a neutral dash, never the Arabic (Mo's rule: every page is one
        # language). It used to fall back to the Arabic name here, which put Arabic letters in the Chinese block of the
        # printed receipt and made the "—" branch on the print sheet dead (FORMS-3, 9 Dec 2026).
        "employee_name_latin": data.employee_name_latin.strip() or "—",
        "job_title": data.job_title.strip(),
        "job_title_zh": data.job_title_zh.strip() or "—",  # item AA: the Chinese block never prints the Arabic title
        "national_id": data.national_id.strip(),
        "start_date": display_date(data.start_date.strip()),
    }
    empty = [name for name, value in values.items() if not value]
    if empty:
        raise ValueError("بيانات إيصال استلام العمل ناقصة: " + "، ".join(empty))
    return values


def receipt_filename(data: WorkStartReceiptData) -> str:
    """Suggested download filename, e.g. «استلام عمل - اسم الموظف.docx»."""
    name = _UNSAFE_FILENAME.sub("-", data.employee_name.strip()) or "موظف"
    return f"استلام عمل - {name}.docx"


def render_receipt_docx(data: WorkStartReceiptData, template_path: Path = TEMPLATE_PATH) -> bytes:
    path = Path(template_path)
    if not path.is_file():
        raise ReceiptTemplateMissing("قالب إيصال استلام العمل لم يُضف بعد.")
    return form_engine.fill_template(path.read_bytes(), receipt_values(data))
