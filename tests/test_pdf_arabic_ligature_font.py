"""A name carrying «الله» prints as the name, not as a box, on the register, the payslip and the employee card.

The shaper emits Arabic presentation forms: «الله» becomes U+FDF2 and lam-alef becomes U+FEFB/U+FEFC. The font used to
come from the device, and DejaVuSans - what a Linux machine without Arial or Tahoma falls back to - carries the
lam-alef forms but no U+FDF2, so «طارق عبد الله» printed «طارق عبد □» on all three documents (14 Dec 2026). The
program bundles IBM Plex Sans Arabic (SIL OFL 1.1, chosen by the owner on 15 Dec 2026), which carries the whole
presentation-forms block, and uses it for Arabic before any device font.

The checks read the built PDF back with pdftotext and compare it with the name after stripping the bidi control
characters the display algorithm adds and applying NFKC, which maps the presentation forms back to their letters. That
is a comparison with the expected name, not an eyeball: a missing glyph shows up as a dropped letter or a replacement
character, and a wrong one as a different name.
"""
import logging
import shutil
import subprocess
import unicodedata
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun

# Two names that reach the shaper as «الله», one that does not, so a pass cannot come from the ligature being skipped.
NAMES = ("طارق عبد الله", "أحمد عبد الله محمود", "طارق عبد الرحمن")
LAM_ALEF_WORDS = "لا غير"
BIDI_CONTROLS = dict.fromkeys(map(ord, "\u202a\u202b\u202c\u202d\u202e\u200e\u200f"), None)


def _normalised(text: str) -> str:
    return unicodedata.normalize("NFKC", text.translate(BIDI_CONTROLS))


def _pdf_text(pdf: bytes, tmp_path) -> str:
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is not installed here; the Linux CI job installs poppler-utils")
    path = tmp_path / "document.pdf"
    path.write_bytes(pdf)
    # encoding="utf-8" is not optional: on Windows text=True decodes with cp1252 and the reader thread dies on the
    # Arabic bytes, returning None instead of text.
    raw = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], check=True, capture_output=True,
                         text=True, encoding="utf-8", errors="strict").stdout
    return _normalised(raw)


def _factory(name: str):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="الاستقبال", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(code="MY-LIG-0001", full_name=name, department_id=dept.id, position="موظف استقبال",
                       hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("6000"),
                       daily_hours=Decimal("8"))
        db.add(emp)
        db.flush()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                         status="approved", created_by="lig")
        db.add(run)
        db.flush()
        db.add(PayrollItem(payroll_run_id=run.id, employee_id=emp.id, employee_name_snapshot=name,
                           employee_code_snapshot=emp.code, department_name_snapshot=dept.name,
                           position_snapshot="موظف استقبال", salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
                           daily_hours=Decimal("8"), net_pay=Decimal("6000")))
    return engine, factory


def _payslip(db) -> bytes:
    from app.payslip import build_payslip_pdf
    run = db.scalar(select(PayrollRun))
    item = db.scalar(select(PayrollItem))
    return build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(UTC), language="ar")


def _register(db) -> bytes:
    from app.payroll_register import build_payroll_register_pdf
    return build_payroll_register_pdf(db, db.scalar(select(PayrollRun)), datetime.now(UTC), language="ar")


def _card(db) -> bytes:
    from app.employee_card_pdf import build_employee_card_pdf
    return build_employee_card_pdf(db, db.scalar(select(Employee)), datetime.now(UTC), language="ar")


BUILDERS = {"the register": _register, "the payslip": _payslip, "the employee card": _card}


@pytest.mark.parametrize("document", sorted(BUILDERS))
@pytest.mark.parametrize("name", NAMES)
def test_the_name_prints_as_itself_on_every_document(document, name, tmp_path):
    _engine, factory = _factory(name)
    with factory() as db:
        text = _pdf_text(BUILDERS[document](db), tmp_path)
    assert name in text, (document, name, text[:400])
    assert "\ufffd" not in text, (document, "a replacement character reached the page")


def test_lam_alef_still_prints_as_the_ligature_it_is(tmp_path):
    """The bundled font carries U+FEFB and U+FEFC, so the fix for «الله» must not cost the lam-alef ligature."""
    from app.reports import _pdf_cell
    shaped = _pdf_cell(LAM_ALEF_WORDS)
    assert "\ufefb" in shaped or "\ufefc" in shaped
    _engine, factory = _factory("طارق عبد الله")
    with factory() as db:
        text = _pdf_text(_payslip(db), tmp_path)
    assert LAM_ALEF_WORDS in text


def test_the_bundled_font_is_the_one_used(monkeypatch):
    from reportlab.pdfbase import pdfmetrics

    from app import reports
    assert reports.BUNDLED_ARABIC_FONT.is_file()
    name = reports._pdf_font_name()
    assert name == reports.BUNDLED_ARABIC_FONT_NAME
    assert name in pdfmetrics.getRegisteredFontNames()


def test_a_missing_bundled_font_falls_back_and_says_so(monkeypatch, caplog, tmp_path):
    """The hotel's log has to show a machine that fell back, instead of a sheet that quietly prints boxes."""
    from pathlib import Path

    from app import reports
    monkeypatch.setattr(reports, "BUNDLED_ARABIC_FONT", tmp_path / "absent.ttf")
    monkeypatch.setattr(reports, "_FALLBACK", {"documents": 0, "hit": False, "path": "", "announced": False})
    device_fonts = [Path(p) for p in ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/tahoma.ttf",
                                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                                      "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf")]
    if not any(path.is_file() for path in device_fonts):
        pytest.skip("no device font on this machine to fall back to")
    with caplog.at_level(logging.WARNING, logger="app.reports"):
        name = reports._pdf_font_name()
        reports._pdf_font_name()          # a second lookup in the same document must not write a second line
    assert name == "MYHotelArabic"
    lines = [r.getMessage() for r in caplog.records if "the bundled Arabic font is missing" in r.getMessage()]
    assert len(lines) == 1, lines          # said at once, because the machine may be closed before the program exits
    assert str(tmp_path / "absent.ttf") in lines[0]


def test_a_run_of_documents_writes_one_fallback_line_with_its_count(monkeypatch, caplog, tmp_path):
    """Twelve documents wrote twenty-one warning lines, which reads as noise. The line comes once, with the count."""
    from pathlib import Path

    from app import reports
    monkeypatch.setattr(reports, "BUNDLED_ARABIC_FONT", tmp_path / "absent.ttf")
    monkeypatch.setattr(reports, "_FALLBACK", {"documents": 0, "hit": False, "path": "", "announced": False})
    device_fonts = [Path(p) for p in ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/tahoma.ttf",
                                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                                      "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf")]
    if not any(path.is_file() for path in device_fonts):
        pytest.skip("no device font on this machine to fall back to")
    with caplog.at_level(logging.WARNING, logger="app.reports"):
        for _document in range(3):
            reports.note_document_start()
            for _lookup in range(5):          # a payslip asks for the font five times
                reports._pdf_font_name()
        reports.report_font_fallback()
    lines = [record.getMessage() for record in caplog.records
             if "the bundled Arabic font is missing" in record.getMessage()]
    assert len(lines) == 2, lines          # one at the first fallback, one with the count when the program exits
    assert str(tmp_path / "absent.ttf") in lines[0]
    assert "3 document(s)" in lines[1]


def test_every_printed_sheet_draws_with_the_bundled_faces():
    """A sheet printed by the browser must not fall back to the machine's fonts.

    The certificate and the experience certificate were served with `font-family: Tahoma, 'DejaVu Sans'` and printed in
    whatever the PC had - Tahoma is not on every machine, and the page the hotel hands to a bank would come out in a
    different face from the payslip beside it. Each printed sheet now includes the bundled faces and names them first,
    and the browser holds the text back (font-display: block) until they are loaded (15 Dec 2026).
    """
    import pathlib
    import re

    templates = pathlib.Path(__file__).resolve().parents[1] / "app" / "templates"
    sheets = sorted(p for p in templates.glob("*print*.html")
                    if p.name not in {"_print_header.html", "print_confirm.html", "_print_fonts.html"})
    assert len(sheets) >= 4, [p.name for p in sheets]
    bundled = {"'MYHotelArabicBundled'", "'MYHotelCJK'"}
    for sheet in sheets:
        text = sheet.read_text(encoding="utf-8")
        assert '_print_fonts.html' in text, f"{sheet.name} prints without the bundled faces"
        families = re.findall(r"font-family\s*:\s*([^;}]+)", text)
        assert families, sheet.name
        for family in families:
            first = family.split(",")[0].strip()
            assert first in bundled, f"{sheet.name} draws with {first}, which is not bundled with the program"
    fonts = templates / "_print_fonts.html"
    text = fonts.read_text(encoding="utf-8")
    for face in ("IBMPlexSansArabic-Regular.ttf", "IBMPlexSansArabic-Bold.ttf", "DroidSansFallbackFull.ttf"):
        assert face in text, face
    assert text.count("font-display:block") >= 3
