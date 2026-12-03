"""Tests for the clearance form backend (item 9ب), rendering with dummy data."""
from __future__ import annotations

import re
import zipfile
from io import BytesIO

import pytest

from app import form_engine
from app.forms_clearance import (
    TEMPLATE_PATH,
    ClearanceDataError,
    ClearanceFormData,
    ClearanceReason,
    clearance_filename,
    clearance_values,
    dummy_clearance_data,
    render_clearance_docx,
)

EXPECTED_PLACEHOLDERS = {
    "date",
    "employee_name",
    "job_title",
    "national_id",
    "reason_resignation",
    "reason_contract_end",
    "reason_termination",
    "reason_other",
    "advance_deduction",
    "basic_salary",
    "amount_received",
}


def filled_text(docx_bytes: bytes) -> str:
    with zipfile.ZipFile(BytesIO(docx_bytes)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return "".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", xml, re.DOTALL))


def test_template_placeholders_match_backend_values():
    asked = form_engine.list_placeholders(TEMPLATE_PATH.read_bytes())
    assert asked == EXPECTED_PLACEHOLDERS
    assert set(clearance_values(dummy_clearance_data())) == EXPECTED_PLACEHOLDERS


def test_render_with_dummy_data_fills_every_field():
    result = render_clearance_docx(dummy_clearance_data())
    text = filled_text(result)
    assert "{{" not in text
    assert "موظف تجريبي" in text
    assert "وظيفة تجريبية" in text
    assert "00000000000000" in text
    assert "2026-01-01" in text
    assert "1000" in text


def test_render_produces_a_valid_docx_zip():
    result = render_clearance_docx(dummy_clearance_data())
    with zipfile.ZipFile(BytesIO(result)) as archive:
        assert "word/document.xml" in archive.namelist()
        assert archive.testzip() is None


@pytest.mark.parametrize(
    ("reason", "marked", "unmarked"),
    [
        (ClearanceReason.RESIGNATION, "reason_resignation", "reason_contract_end"),
        (ClearanceReason.CONTRACT_END, "reason_contract_end", "reason_termination"),
        (ClearanceReason.TERMINATION, "reason_termination", "reason_resignation"),
    ],
)
def test_reason_checkbox_marks_only_the_chosen_reason(reason, marked, unmarked):
    data = dummy_clearance_data()
    values = clearance_values(
        ClearanceFormData(
            date=data.date,
            employee_name=data.employee_name,
            job_title=data.job_title,
            national_id=data.national_id,
            reason=reason,
            basic_salary=data.basic_salary,
            amount_received=data.amount_received,
        )
    )
    assert values[marked] == "X"
    assert values[unmarked] == ""
    assert values["reason_other"] == ""


def test_other_reason_carries_its_text():
    data = dummy_clearance_data()
    values = clearance_values(
        ClearanceFormData(
            date=data.date,
            employee_name=data.employee_name,
            job_title=data.job_title,
            national_id=data.national_id,
            reason=ClearanceReason.OTHER,
            reason_other="سبب تجريبي آخر",
            basic_salary=data.basic_salary,
            amount_received=data.amount_received,
        )
    )
    assert values["reason_other"] == "سبب تجريبي آخر"
    assert values["reason_resignation"] == ""


def test_other_reason_without_text_raises():
    data = dummy_clearance_data()
    with pytest.raises(ClearanceDataError):
        clearance_values(
            ClearanceFormData(
                date=data.date,
                employee_name=data.employee_name,
                job_title=data.job_title,
                national_id=data.national_id,
                reason=ClearanceReason.OTHER,
                basic_salary=data.basic_salary,
                amount_received=data.amount_received,
            )
        )


def test_missing_required_field_raises():
    with pytest.raises(ClearanceDataError, match="اسم الموظف"):
        clearance_values(
            ClearanceFormData(
                date="2026-01-01",
                employee_name=" ",
                job_title="وظيفة",
                national_id="00000000000000",
                reason=ClearanceReason.RESIGNATION,
                basic_salary="1000",
                amount_received="1000",
            )
        )


def test_empty_advance_deduction_defaults_to_zero():
    values = clearance_values(
        ClearanceFormData(
            date="2026-01-01",
            employee_name="موظف",
            job_title="وظيفة",
            national_id="00000000000000",
            reason=ClearanceReason.RESIGNATION,
            advance_deduction="",
            basic_salary="1000",
            amount_received="1000",
        )
    )
    assert values["advance_deduction"] == "0"


def test_filename_uses_employee_name_and_stays_filesystem_safe():
    data = ClearanceFormData(
        date="2026-01-01",
        employee_name='موظف/تجريبي:اختبار',
        job_title="وظيفة",
        national_id="00000000000000",
        reason=ClearanceReason.RESIGNATION,
        basic_salary="1000",
        amount_received="1000",
    )
    filename = clearance_filename(data)
    assert filename.endswith(".docx")
    assert filename.startswith("إخلاء طرف - ")
    assert "/" not in filename and ":" not in filename


_NEUTRAL_AUTHORS = {"", "HR System"}


def _core_xml(docx_bytes: bytes) -> str:
    with zipfile.ZipFile(BytesIO(docx_bytes)) as archive:
        return archive.read("docProps/core.xml").decode("utf-8")


def _assert_core_is_neutral(core: str) -> None:
    assert "@" not in core
    for tag in ("dc:creator", "cp:lastModifiedBy"):
        found = re.search(rf"<{tag}>(.*?)</{tag}>|<{tag}/>", core)
        value = (found.group(1) or "") if found else ""
        assert value in _NEUTRAL_AUTHORS, f"{tag} carries a non-neutral value"
    assert "2026-01-01T00:00:00Z" in core


def test_template_metadata_has_no_personal_name_or_email():
    template = TEMPLATE_PATH.read_bytes()
    _assert_core_is_neutral(_core_xml(template))
    with zipfile.ZipFile(BytesIO(template)) as archive:
        for name in archive.namelist():
            if name.endswith((".xml", ".rels")):
                assert "@" not in archive.read(name).decode("utf-8"), name


def test_rendered_output_keeps_neutral_metadata():
    result = render_clearance_docx(dummy_clearance_data())
    _assert_core_is_neutral(_core_xml(result))


def test_decision_3_screen_shows_the_calculated_net_and_warns_on_a_difference():
    """Decision 3: the screen shows the calculated net dues and warns, without blocking, when the typed
    amount differs. The route supplies connected.calculated_net; this pins the screen side of it."""
    from pathlib import Path
    from app.i18n import EN, ZH
    from app.pending_wording import PENDING_LABELS, pending_label
    template = (Path(__file__).resolve().parents[1] / "app" / "templates" / "forms_clearance.html").read_text(encoding="utf-8")
    assert "{% if connected and connected.calculated_net is not none %}" in template
    # The label is not approved yet, so it comes from the one pending-wording constant and is never inlined.
    assert "<span>{{ connected.net_label }}</span>" in template
    assert pending_label("clearance_calculated_net", "en") == "Calculated net dues"
    assert pending_label("clearance_calculated_net", "zh") == "计算出的应付净额"
    assert set(PENDING_LABELS["clearance_calculated_net"]) == {"ar", "en", "zh"}
    assert "id=\"clearance-difference\"" in template and "hidden" in template
    assert "const clearanceNet={{ (connected.calculated_net if connected and connected.calculated_net is not none else '')|tojson }};" in template
    assert "input[name=\"amount_received\"]" in template
    warning = "تنبيه: المبلغ المكتوب يختلف عن صافي المستحقات المحسوب. راجعه قبل الطباعة."
    assert warning in template and warning in EN and warning in ZH
