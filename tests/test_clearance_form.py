"""Tests for the clearance form backend (item 9ب), rendering with dummy data."""
from __future__ import annotations

import re
import shutil
import subprocess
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
    "employee_name_latin",
    "job_title_zh",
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
    assert "01/01/2026" in text
    # Whole pounds carry their separator on the printed sheet (the approved rule: no piastres in any printout),
    # so the figure prints 1,000 rather than 1000 (Main, 7 Dec 2026).
    assert "1,000" in text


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
    amount differs. The route supplies connected.calculated_net and the sentence itself; this pins the screen
    side of it, and the sentence with its three figures is pinned where the route runs
    (tests/test_forms_screens.py::test_clearance_difference_warning_prints_in_the_page_language)."""
    from pathlib import Path
    from app.forms_routes import CLEARANCE_WARNING
    from app.i18n import EN, ZH
    template = (Path(__file__).resolve().parents[1] / "app" / "templates" / "forms_clearance.html").read_text(encoding="utf-8")
    assert "{% if connected and connected.calculated_net is not none %}" in template
    # Mo approved this label (his reply "1" at 18:12:12 on 3 Dec, relayed by Main), so it lives in the catalog.
    assert "<span>صافي المستحقات المحسوب</span>" in template
    assert EN["صافي المستحقات المحسوب"] == "Calculated net dues"
    assert ZH["صافي المستحقات المحسوب"] == "计算出的应付净额"
    # The difference is worked out on the server: one sentence carrying the written amount, the computed dues and
    # the difference, which the template renders. The screen carries no client-side difference element and no
    # second one-line hint beside it (Main, 7 Dec 2026: the three-figure sentence is the only warning).
    assert "{% if warning %}" in template and "{{ warning }}" in template
    assert 'id="clearance-difference"' not in template
    assert "clearanceNet" not in template
    for language in ("ar", "en", "zh"):
        sentence = CLEARANCE_WARNING[language]
        assert "{written}" in sentence and "{computed}" in sentence and "{difference}" in sentence
    assert 'name="amount_received"' in template
    # The hidden confirm fields are what let a clerk print a differing amount knowingly, in one more click.
    assert 'name="confirm_amount"' in template

# ---- FORMS-4: one field at its maximum length must not push the sheet to a second page -------------------------

def _page_count(tmp_path, docx_bytes, name):
    pdf_dir = tmp_path / "pdf"
    pdf_dir.mkdir(exist_ok=True)
    source = tmp_path / (name + ".docx")
    source.write_bytes(docx_bytes)
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(pdf_dir), str(source)],
                   check=True, capture_output=True, timeout=110)
    info = subprocess.run(["pdfinfo", str(pdf_dir / (name + ".pdf"))], check=True, capture_output=True, text=True)
    return int(re.search(r"Pages:\s+(\d+)", info.stdout).group(1))


def test_every_long_field_at_seventy_characters_together_prints_one_page(tmp_path):
    """FORMS-4 (Claude review through Main, 9 Dec 2026): one box at its longest made the Word sheet two pages, the
    second carrying only the signature block.

    Measured on this box by rendering the Word sheet: with all five long text fields at 70 characters at the same
    time the sheet is one page; at 75 it is two. The three long fields other than the names now stop at 70 for that
    reason, and the two name boxes keep the screen's 120 (each of them alone at 120 is one page). It used to fill
    every field at 60 and stop there; 70 is the measured ceiling of this layout (Main, 10 Dec 2026).
    """
    if not (shutil.which("soffice") and shutil.which("pdfinfo")):
        pytest.skip("LibreOffice and poppler are needed to count pages; run this where they are installed")
    from dataclasses import replace

    # Unbroken text, the way a clerk fills a box: spaced words wrap differently and passed while the real input did not
    # (Main, 10 Dec 2026, 02:45).
    fillers = {"employee_name": "ا", "job_title": "ب", "job_title_zh": "员",
               "employee_name_latin": "A", "reason_other": "ج"}
    data = dummy_clearance_data()
    for attribute, filler in fillers.items():
        data = replace(data, **{attribute: filler * 70})
    data = replace(data, reason=ClearanceReason.OTHER)
    pages = _page_count(tmp_path, render_clearance_docx(data), "all_fields_70")
    assert pages == 1, f"every long field at 70 characters printed {pages} pages"


def test_a_field_past_its_screen_maximum_is_refused_by_name():
    from dataclasses import replace

    data = replace(dummy_clearance_data(), job_title="وظيفة " * 40)
    with pytest.raises(ClearanceDataError) as caught:
        render_clearance_docx(data)
    assert "المسمى الوظيفي" in str(caught.value) and "70" in str(caught.value)
    # The national id keeps the screen's own 20, not the 120 of the name boxes.
    data = replace(dummy_clearance_data(), national_id="1" * 21)
    with pytest.raises(ClearanceDataError) as caught:
        render_clearance_docx(data)
    assert "الرقم القومي" in str(caught.value) and "20" in str(caught.value)


def test_the_word_sheet_refuses_a_total_it_cannot_hold_on_one_page():
    """The Word file had no page check at all: two names at 120 characters each print two pages even with the other
    three fields empty, and the employee was handed the file without a word (Main, 10 Dec 2026). The budget is the one
    measured by rendering this template, in characters, because LibreOffice is not on the hotel laptop."""
    from dataclasses import replace

    from app.forms_clearance import NAME_CHARACTER_BUDGET, TEXT_CHARACTER_BUDGET

    assert (NAME_CHARACTER_BUDGET, TEXT_CHARACTER_BUDGET) == (180, 210)
    # Each name inside its own 120 is still refused together: 120 + 120 is past the 180 the page holds.
    data = replace(dummy_clearance_data(), employee_name="ا" * 120, employee_name_latin="A" * 120)
    with pytest.raises(ClearanceDataError) as caught:
        render_clearance_docx(data)
    assert "صفحة واحدة" in str(caught.value) and "180" in str(caught.value)
    # The text budget is the sum of the three field limits (3 x 70), so the per-field refusal is what enforces it; a
    # fourth field or a raised limit would meet the budget instead of printing a second page.
    assert TEXT_CHARACTER_BUDGET == 70 * 3
    data = replace(dummy_clearance_data(), job_title="ب" * 70, job_title_zh="员" * 70,
                   reason_other="ج" * 71, reason=ClearanceReason.OTHER)
    with pytest.raises(ClearanceDataError) as caught:
        render_clearance_docx(data)
    assert "70" in str(caught.value)
    # At the budget it renders.
    data = replace(dummy_clearance_data(), employee_name="ا" * 90, employee_name_latin="A" * 90,
                   job_title="ب" * 70, job_title_zh="员" * 70, reason_other="ج" * 70,
                   reason=ClearanceReason.OTHER)
    assert render_clearance_docx(data)[:2] == b"PK"


def test_solid_text_at_seventy_characters_on_all_three_fields_prints_one_page(tmp_path):
    """The same render as the hotel clerk gets, with unbroken text: 210 characters across the three text fields.

    Measured before the layout change: 204 characters printed one page and 205 printed two, the second holding only the
    Chinese signature line, so the 210 budget was a claim the layout did not keep. The fix was in the layout (paragraph
    spacing), not the limits: lowering a field to 68 to make room was refused because it squeezes the content instead
    (Main, 10 Dec 2026, 02:44). This test measures pages from the rendered file, never from a character count.
    """
    if not (shutil.which("soffice") and shutil.which("pdfinfo")):
        pytest.skip("LibreOffice and poppler are needed to count pages; run this where they are installed")
    from dataclasses import replace

    data = replace(dummy_clearance_data(), employee_name="ا" * 20, employee_name_latin="A" * 20,
                   job_title="ب" * 70, job_title_zh="员" * 70, reason_other="ج" * 70,
                   reason=ClearanceReason.OTHER)
    assert len(data.job_title) + len(data.job_title_zh) + len(data.reason_other) == 210
    docx_bytes = render_clearance_docx(data)
    pages = _page_count(tmp_path, docx_bytes, "solid_three_fields_70")
    assert pages == 1, f"three solid fields at 70 characters each printed {pages} pages"

    # The Chinese signature line is the block that used to spill, so it has to be on that one page.
    from app import forms_clearance as fc
    import zipfile
    import io as _io
    with zipfile.ZipFile(_io.BytesIO(docx_bytes)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert "人力资源部签字" in xml, "the Chinese signature line is missing from the rendered sheet"


def test_a_latin_name_is_generated_when_hr_typed_none():
    """Names are entered in Arabic and the Latin spelling appears in the English and Chinese pages (Mo, 1 Dec 12:59).

    The generator only ran in the suggestion flow, so an employee typed in Arabic only left the Latin field empty and
    a legal sheet printed a dash in the name field. A dash or a blank in a name field is never allowed on a printed
    page (Main, 10 Dec 2026, 03:48).
    """
    from types import SimpleNamespace
    from app.ar_translit import latin_name

    typed = SimpleNamespace(full_name="أحمد محمد علي", full_name_latin="Ahmed Mohamed Ali")
    assert latin_name(typed) == "Ahmed Mohamed Ali"          # what HR typed wins
    for empty in (None, "", "   "):
        untyped = SimpleNamespace(full_name="أحمد محمد علي", full_name_latin=empty)
        assert latin_name(untyped) == "Ahmed Mohamed Ali"     # generated, never a dash
    assert latin_name(SimpleNamespace(full_name="عبد الرحمن سيد", full_name_latin=None)) == "Abdelrahman Sayed"
    # Nothing to spell: the Arabic name is the only name there is.
    assert latin_name(SimpleNamespace(full_name="محمد", full_name_latin=None)) == "Mohamed"


def test_the_four_print_paths_take_the_latin_name_from_one_place():
    """Clearance, the salary certificate, the work-start receipt and a bilingual report all print a Latin name.

    Four callers agreeing by accident is not one source: each must take it from latin_name(employee), and none may
    read the stored column for printing (Main, 10 Dec 2026, 03:51).
    """
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for relative in ("app/forms_routes.py", "app/salary_certificate.py", "app/main.py", "app/report_builder.py"):
        text = (root / relative).read_text(encoding="utf-8")
        assert "from app.ar_translit import latin_name" in text, relative
        assert "latin_name(employee)" in text, relative
    for relative in ("app/salary_certificate.py", "app/report_builder.py"):
        assert "full_name_latin" not in (root / relative).read_text(encoding="utf-8"), relative
