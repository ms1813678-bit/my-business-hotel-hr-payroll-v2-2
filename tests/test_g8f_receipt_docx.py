"""The work-start receipt Word template (استلام عمل): one page, the Arabic block then the Chinese block under one
letterhead and one transparent logo (Mo's one-sheet decision, 5 Dec 2026).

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
    # <w:t> or <w:t xml:space="preserve">; the pattern must not swallow <w:tab/>, which is a tab, not text.
    return ["".join(re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", p, re.S)) for p in re.findall(r"<w:p>.*?</w:p>", xml, re.S)]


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
    for index, sheet in enumerate(receipt_sheets(DATA)):
        if index == 0:  # one letterhead for the one sheet
            expected.append(sheet.hotel)
        expected.append(sheet.title)
        expected += [f"{label}: {value}" for label, value in sheet.fields]
        expected += list(sheet.paragraphs)
        expected += [f"{label}: {'.' * 40}" for label in sheet.signatures]
    assert [p for p in paragraphs if p] == expected  # the logo paragraphs hold no text


def test_arabic_wording_bytes_are_the_provisional_text_unchanged():
    paragraphs = _paragraphs(_document(TEMPLATE_PATH.read_bytes()))
    assert "نموذج استلام عمل".encode() in "\n".join(paragraphs).encode()
    assert "员工到岗确认表" in paragraphs and "M.Y. Business Hotel" in paragraphs
    assert "توقيع الموظف: " + "." * 40 in paragraphs


def test_arabic_sheet_is_right_to_left_and_chinese_sheet_is_not():
    xml = _document(TEMPLATE_PATH.read_bytes())
    ar, zh = xml.split("员工到岗确认表")[0], xml.split("员工到岗确认表")[1]
    assert "<w:bidi/>" in ar and "<w:rtl/>" in ar
    assert "<w:bidi/>" not in zh.split("<w:sectPr>")[0].split("</w:p>", 1)[1]


def test_the_chinese_block_follows_the_arabic_one_on_the_same_page():
    xml = _document(TEMPLATE_PATH.read_bytes())
    assert "<w:pageBreakBefore/>" not in xml
    assert xml.index("نموذج استلام عمل") < xml.index("员工到岗确认表")


def test_the_sheet_carries_the_transparent_logo_once():
    z = zipfile.ZipFile(TEMPLATE_PATH)
    xml = z.read("word/document.xml").decode()
    assert xml.count("<w:drawing>") == 1 and xml.count('name="HotelLogo"') == 1
    rels = z.read("word/_rels/document.xml.rels").decode()
    assert 'Id="rIdHotelLogo"' in rels and 'Target="media/hotel-logo.png"' in rels
    assert xml.count('r:embed="rIdHotelLogo"') == 1
    assert z.read("word/media/hotel-logo.png") == LOGO.read_bytes()
    assert 'Extension="png"' in z.read("[Content_Types].xml").decode()
    assert "softEdge" not in xml and z.testzip() is None
    # the logo sits above the hotel name, and the Chinese block adds no second letterhead
    assert xml.index('name="HotelLogo"') < xml.index("M.Y. Business Hotel")
    assert xml.count("M.Y. Business Hotel") == 1  # one letterhead, so the name appears once


def test_missing_value_still_refuses():
    with pytest.raises(ValueError):
        render_receipt_docx(WorkStartReceiptData("2026-01-01", " ", "x", "0", "2026-01-02"))


def test_printed_result_is_one_page_with_one_logo(tmp_path):
    if not (shutil.which("soffice") and shutil.which("pdfinfo") and shutil.which("pdfimages")):
        pytest.skip("LibreOffice/poppler not available; run scripts/verify_work_start_receipt.py where they are")
    result = subprocess.run([sys.executable, "-m", "scripts.verify_work_start_receipt"], cwd=ROOT,
                            capture_output=True, text=True, timeout=110)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "pages: 1" in result.stdout and "{1: 1}" in result.stdout
