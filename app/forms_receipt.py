"""Work-start receipt (استلام عمل) rendering, item 9أ. SKELETON ONLY.

No template or sample exists yet, so the field list below is provisional and
will change when the owner's sample arrives. The module only wires the
generic engine to a template path and fails with a clear message while the
template is missing. Nothing here is exposed through a route.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app import form_engine

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "forms" / "work_start_receipt.docx"


class ReceiptTemplateMissing(RuntimeError):
    """The work-start receipt template has not been supplied yet."""


@dataclass(frozen=True)
class WorkStartReceiptData:
    date: str
    employee_name: str
    job_title: str
    national_id: str
    start_date: str


def receipt_values(data: WorkStartReceiptData) -> dict[str, str]:
    values = {
        "date": data.date.strip(),
        "employee_name": data.employee_name.strip(),
        "job_title": data.job_title.strip(),
        "national_id": data.national_id.strip(),
        "start_date": data.start_date.strip(),
    }
    empty = [name for name, value in values.items() if not value]
    if empty:
        raise ValueError("بيانات إيصال استلام العمل ناقصة: " + "، ".join(empty))
    return values


def render_receipt_docx(data: WorkStartReceiptData, template_path: Path = TEMPLATE_PATH) -> bytes:
    path = Path(template_path)
    if not path.is_file():
        raise ReceiptTemplateMissing("قالب إيصال استلام العمل لم يُضف بعد.")
    return form_engine.fill_template(path.read_bytes(), receipt_values(data))
