"""The work-start receipt Word template (استلام عمل): Arabic front, Chinese back, transparent logo on each.

LABELLED DEFAULT: wording is lane E's provisional receipt text (forms_print.receipt_sheets), not the owner's
sample. The .docx is binary, so these tests open the zip and compare it with the print page's own wording.
Scope source: the coordinator's assignment (30 Nov 2026 00:08), recorded here as source, not as authority.
Synthetic data only (G8F).
"""
import importlib.util
import re
import shutil
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from app import form_engine
from app.forms_print import receipt_sheets
from app.forms_receipt import TEMPLATE_PATH, WorkStartReceiptData, receipt_values, render_receipt_docx

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "app" / "static" / "hotel-logo-transparent.png"
DATA = WorkStartReceiptData("2026-01-01", "موظف G8F", "وظيفة G8F", "00000000000000", "2026-01-02")


def _builder():
    spec = importlib.util.spec_from_file_location("build_receipt_tpl", ROOT / "scripts" / "build_work_start_receipt_template.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _document(blob: bytes) -> str:
    return zipfile.ZipFile(BytesIO(blob)).read("word/document.xml").decode("utf-8")


def _paragraphs(xml: str) -> list[str]:
    return ["".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S)) for p in re.findall(r"<w:p>.*?</w:p>", xml, re.S)]


def test_template_exists_and_has_exactly_the_receipt_placeholders():
    assert TEMPLATE_PATH.is_file()
    assert form_engine.list_placeholders(TEMPLATE_PATH.read_bytes()) == set(receipt_values(DATA))


def test_committed_template_is_what_the_build_script_produces(tmp_path):
    out = tmp_path / "t.docx"
    _builder().build(out)
    built, committed = zipfile.ZipFile(out), zipfile.ZipFile(TEMPLATE_PATH)
    assert sorted(built.namelist()) == sorted(committed.namelist())
    for name in built.namelist():
        assert built.read(name) == committed.read(name), name


def test_filled_text_is_the_print_pages_wording_sheet_by_sheet():
    filled = render_receipt_docx(DATA)
    assert "{{" not in _document(filled)
    paragraphs = _paragraphs(_document(filled))
    expected = []
    for sheet in receipt_sheets(DATA):
        expected += [sheet.hotel, sheet.title]
        expected += [f"{label}: {value}" for label, value in sheet.fields]
        expected += list(sheet.paragraphs)
        expected += [f"{label}: {'.' * 40}" for label in sheet.signatures]
    assert [p for p in paragraphs if p] == expected  # the logo paragraphs hold no text


def test_arabic_wording_bytes_are_the_provisional_text_unchanged():
    paragraphs = _paragraphs(_document(TEMPLATE_PATH.read_bytes()))
    assert "نموذج استلام عمل".encode() in "\n".join(paragraphs).encode()
    assert "员工到岗确认表" in paragraphs and "米亚酒店" in paragraphs
    assert "توقيع الموظف: " + "." * 40 in paragraphs


def test_arabic_sheet_is_right_to_left_and_chinese_sheet_is_not():
    xml = _document(TEMPLATE_PATH.read_bytes())
    ar, zh = xml.split("米亚酒店")[0], xml.split("米亚酒店")[1]
    assert "<w:bidi/>" in ar and "<w:rtl/>" in ar
    assert "<w:bidi/>" not in zh.split("<w:sectPr>")[0].split("</w:p>", 1)[1]


def test_exactly_one_page_break_puts_the_chinese_sheet_on_the_back():
    xml = _document(TEMPLATE_PATH.read_bytes())
    assert xml.count("<w:pageBreakBefore/>") == 1
    assert xml.index("<w:pageBreakBefore/>") < xml.index("米亚酒店") > xml.index("M.Y. Business Hotel")


def test_each_sheet_carries_the_transparent_logo():
    z = zipfile.ZipFile(TEMPLATE_PATH)
    xml = z.read("word/document.xml").decode()
    assert xml.count("<w:drawing>") == 2 and xml.count('name="HotelLogo"') == 2
    rels = z.read("word/_rels/document.xml.rels").decode()
    assert 'Id="rIdHotelLogo"' in rels and 'Target="media/hotel-logo.png"' in rels
    assert xml.count('r:embed="rIdHotelLogo"') == 2
    assert z.read("word/media/hotel-logo.png") == LOGO.read_bytes()
    assert 'Extension="png"' in z.read("[Content_Types].xml").decode()
    assert "softEdge" not in xml and z.testzip() is None
    # each logo sits above its sheet's hotel name
    assert xml.index('name="HotelLogo"') < xml.index("M.Y. Business Hotel")
    assert xml.rindex('name="HotelLogo"') < xml.index("米亚酒店")


def test_missing_value_still_refuses():
    with pytest.raises(ValueError):
        render_receipt_docx(WorkStartReceiptData("2026-01-01", " ", "x", "0", "2026-01-02"))


def test_printed_result_is_two_pages_with_a_logo_on_each(tmp_path):
    if not (shutil.which("soffice") and shutil.which("pdfinfo") and shutil.which("pdfimages")):
        pytest.skip("LibreOffice/poppler not available; run scripts/verify_work_start_receipt.py where they are")
    result = subprocess.run([sys.executable, "-m", "scripts.verify_work_start_receipt"], cwd=ROOT,
                            capture_output=True, text=True, timeout=110)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "pages: 2" in result.stdout and "{1: 1, 2: 1}" in result.stdout
