"""The transparent logo is inside the Word and Excel downloads too.

Scope source: the coordinator's relay of the owner's reply "1" of 29 Nov 2026 22:54 (add the logo
to the DOCX and Excel downloads). The .docx templates are binary, so these tests are the review
evidence: they open the zip and check the picture part, the relationship and the drawing.
Synthetic data only (G8F prefix).
"""
import hashlib
import re
import sys
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

import app.print_layout as print_layout
import app.report_builder as rb
from app.db import Base
from app.forms_clearance import dummy_clearance_data, render_clearance_docx
from app.job_application import dummy_data, render_docx
from test_g8f_print_logo_everywhere import _factory

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "app" / "static" / "hotel-logo-transparent.png"
FORMS = ROOT / "app" / "templates" / "forms"
sys.path.insert(0, str(ROOT))
from scripts.docx_logo import has_logo  # noqa: E402


def _parts(docx: bytes):
    z = zipfile.ZipFile(BytesIO(docx))
    return z, z.read("word/document.xml").decode("utf-8")


@pytest.mark.parametrize("name", ["clearance.docx", "job_application.docx"])
def test_template_carries_the_transparent_logo(name):
    blob = (FORMS / name).read_bytes()
    assert has_logo(blob)
    z, doc = _parts(blob)
    # exactly one drawing, its relationship exists, and the picture bytes are the transparent file
    assert doc.count("<w:drawing>") == 1
    rid = re.search(r'r:embed="([^"]+)"', doc).group(1)
    rels = z.read("word/_rels/document.xml.rels").decode()
    target = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % rid, rels) or re.search(r'Target="([^"]+)"[^>]*Id="%s"' % rid, rels)
    assert hashlib.sha256(z.read("word/" + target.group(1))).hexdigest() == hashlib.sha256(LOGO.read_bytes()).hexdigest()
    assert "softEdge" not in doc
    assert 'Extension="png"' in z.read("[Content_Types].xml").decode() or name == "clearance.docx"
    assert z.testzip() is None


def test_application_logo_paragraph_is_small_and_tight():
    # 1.3 cm tall with no paragraph spacing keeps the one-page form on one page (see test_page_counts)
    doc = _parts((FORMS / "job_application.docx").read_bytes())[1]
    assert 'cy="468000"' in doc
    assert '<w:spacing w:before="0" w:after="0"/>' in doc.split("</w:p>")[0]


def test_clearance_old_white_backed_picture_is_gone():
    z, _ = _parts((FORMS / "clearance.docx").read_bytes())
    media = [n for n in z.namelist() if n.startswith("word/media/")]
    assert len(media) == 1 and z.read(media[0]) == LOGO.read_bytes()


def test_filled_downloads_keep_the_logo_and_leave_no_placeholder():
    for blob in (render_clearance_docx(dummy_clearance_data()), render_docx(dummy_data())):
        assert has_logo(blob)
        assert "{{" not in _parts(blob)[1]


def _custom(db):
    selection = rb.ReportSelection()
    selection.report_type = "payroll"
    selection.period_choice = "custom"
    selection.start_date = date(2026, 11, 1)
    selection.end_date = date(2026, 11, 30)
    selection.fields = ["emp_name", "emp_code", "pay_basic", "pay_net"]
    return rb.build_custom_workbook(db, selection, language="ar")


def _hr(db):
    from app.reports import build_hr_workbook
    return build_hr_workbook(db, date(2026, 11, 1), date(2026, 11, 30), language="ar")


def _book(builder):
    engine, factory = _factory()
    try:
        with factory() as db:
            return load_workbook(BytesIO(builder(db)))
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_custom_workbook_default_puts_the_logo_inside_the_table_and_rows_do_not_move():
    wb = _book(_custom)
    sheet = wb.worksheets[0]
    assert len(sheet._images) == 1
    anchor = sheet._images[0].anchor._from
    assert (anchor.row, anchor.col) == (0, sheet.max_column - 1)  # last table column, title row
    ext = sheet._images[0].anchor.ext
    assert ext.height == 48 * 9525 and abs(ext.width / ext.height - 386 / 362) < 0.02
    assert sheet.row_dimensions[1].height >= 38  # tall enough for the 36 pt logo
    assert sheet["A1"].font.bold and [c.value for c in sheet[4]][0]  # title in row 1, header in row 4
    assert not sheet.print_area  # default print area is the used range, which holds the logo


def test_custom_workbook_outside_mode_prints_the_table_only(monkeypatch):
    monkeypatch.setattr(print_layout, "XLSX_LOGO_MODE", "outside")
    sheet = _book(_custom).worksheets[0]
    anchor = sheet._images[0].anchor._from
    assert anchor.col >= sheet.max_column  # beside the table
    assert sheet.print_area and sheet.print_area.endswith(f"${sheet.max_row}")
    assert sheet["A1"].font.bold and [c.value for c in sheet[4]][0]


def test_page_counts_do_not_grow(tmp_path):
    import shutil
    import subprocess
    if not (shutil.which("soffice") and shutil.which("pdfinfo")):
        pytest.skip("LibreOffice not available; run scripts/verify_office_logo.py where it is")
    result = subprocess.run([sys.executable, "-m", "scripts.verify_office_logo"], cwd=ROOT,
                            capture_output=True, text=True, timeout=110)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "application_with_logo: 1" in result.stdout


def test_hr_workbook_has_one_logo_per_sheet_and_header_stays_in_row_1():
    wb = _book(_hr)
    assert wb.worksheets
    for sheet in wb.worksheets:
        assert len(sheet._images) == 1, sheet.title
        assert sheet.cell(1, 1).value  # header row untouched
        assert sheet._images[0].anchor._from.col >= sheet.max_column  # beside the table, over no cell
        assert sheet.print_area  # paper holds the table only, so no extra printed page


@pytest.mark.parametrize("builder", [_custom, _hr])
def test_workbooks_have_no_image_when_slot_is_empty(builder, monkeypatch):
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", None)
    wb = _book(builder)
    assert all(len(s._images) == 0 for s in wb.worksheets)


def test_department_workbook_export_passes_the_logo(monkeypatch):
    import app.department_workbook as dw
    import app.department_workbook_projection as proj
    from app.leave_manual_opening import build_manual_opening_preview_workbook

    seen = {}
    monkeypatch.setattr(proj, "projection_integrity", lambda p: p.integrity_sha256)
    monkeypatch.setattr(dw, "build_department_workbook", lambda **kw: seen.update(kw) or (b"", None))
    projection = SimpleNamespace(integrity_sha256="x", establishes_spendable_credit=False,
                                 opening_effective_start=date(2026, 11, 1), employees=())
    build_manual_opening_preview_workbook(projection=projection, department="G8F", month_start=date(2026, 11, 1))
    assert seen["approved_print_logo"] == print_layout.logo_file_path() != None  # noqa: E711


def test_department_workbook_logo_keeps_its_proportions():
    from datetime import timedelta
    from decimal import Decimal
    from app.department_workbook import (BalanceSnapshot, DepartmentWorkbookEmployee,
                                         build_department_workbook)
    month = date(2026, 5, 1)
    snap = BalanceSnapshot(Decimal("1.50"), Decimal("8.25"), Decimal("2.00"))
    employee = DepartmentWorkbookEmployee(1, "1001", "موظف G8F", date(2026, 1, 1),
                                          frozenset(month + timedelta(days=n) for n in range(31)), snap, snap, snap)
    payload, _ = build_department_workbook(department="G8F", month_start=month, employees=(employee,),
                                           approved_print_logo=LOGO)
    for sheet in load_workbook(BytesIO(payload)).worksheets:
        assert len(sheet._images) == 1
        image = sheet._images[0]
        ext = image.anchor.ext  # displayed size in EMU (9525 per pixel)
        assert ext.height == 54 * 9525 and abs(ext.width / ext.height - 386 / 362) < 0.02
