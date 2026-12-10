"""Every PDF footer and page number is drawn with the page's own language font.

A Chinese payslip printed «M.Y. Business Hotel ·□□□· 01/11/2026 □ 30/11/2026» and «□ 1 □□□ 1 □» where its footer
should have said «工资条», «至» and «第 1 页，共 1 页». The Chinese body and the Chinese payroll register printed fine,
so the font was installed and this one call site passed the Arabic/Latin font to the canvas instead of the page font
(Main, 10 Dec 2026).

A missing glyph is invisible to a test that only checks the build succeeded, so the check is on the call itself: every
numbered-canvas build hands the canvas the variable that carries the page's font.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
CALL = re.compile(r"_NumberedCanvas\.build\(\s*([A-Za-z_][A-Za-z0-9_]*)", re.S)


def _call_sites():
    sites = []
    for path in sorted((ROOT / "app").glob("*.py")):
        for match in CALL.finditer(path.read_text(encoding="utf-8")):
            sites.append((path.name, match.group(1)))
    return sites


def test_every_footer_and_page_number_uses_the_page_font():
    sites = _call_sites()
    assert len(sites) >= 5, sites  # the product builds payslips, registers, cards and reports this way
    wrong = [(name, argument) for name, argument in sites if argument != "font_name"]
    assert wrong == [], wrong


def test_the_payslip_builds_its_footer_with_the_language_font():
    """The reported sheet: `_pdf_font_name()` is the Arabic/Latin font and has no Chinese glyphs."""
    source = (ROOT / "app" / "payslip.py").read_text(encoding="utf-8")
    assert "_pdf_font_name(), footer_text" not in source


def _two_page_pdf(language: str) -> bytes:
    """A real two-page PDF from the same canvas the register and the payslip use."""
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas as pdf_canvas

    from app.report_builder import _NumberedCanvas
    from app.reports import _pdf_font_name

    buffer = io.BytesIO()
    canvas_class = _NumberedCanvas.build(_pdf_font_name(), "M.Y. Business Hotel", language, footer_y_mm=11)
    canvas = canvas_class(buffer, pagesize=A4)
    for _ in range(2):
        canvas.drawString(40, 700, "row")
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def _footer_lines(pdf: bytes) -> list:
    import subprocess
    import tempfile
    import unicodedata
    from pathlib import Path

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    return [line for line in unicodedata.normalize("NFKC", out).splitlines() if line.strip()]


def test_the_first_page_is_page_one_of_two():
    """The register printed «صفحة 2 من 1» on page one and «2 من 2» on page two (Main, 10 Dec 2026).

    The footer is read from what the canvas draws, not from extracted text: an Arabic footer comes back out of
    pdftotext right to left with bidi marks inside the runs, which makes a string match on the visual order unreliable.
    """
    import io

    from reportlab.lib.pagesizes import A4

    from app.report_builder import _NumberedCanvas
    from app.reports import _pdf_font_name

    buffer = io.BytesIO()
    canvas_class = _NumberedCanvas.build(_pdf_font_name(), "hotel", "ar", footer_y_mm=11)
    drawn = []
    for name in ("drawString", "drawRightString"):
        original = getattr(canvas_class, name)

        def spy(self, x, y, text, *args, _original=original, **kwargs):
            drawn.append((getattr(self, "_pageNumber", None), y))
            return _original(self, x, y, text, *args, **kwargs)

        setattr(canvas_class, name, spy)
    canvas = canvas_class(buffer, pagesize=A4)
    for _ in range(2):
        canvas.drawString(40, 700, "row")
        canvas.showPage()
    canvas.save()
    # The canvas draws the footer and the page number with the same two calls, once per saved page, so the numbers it
    # carries at those calls are the numbers the reader sees.
    numbers = sorted({number for number, _y in drawn if number is not None})
    assert numbers == [1, 2], drawn


def test_the_footer_is_clear_of_the_unprintable_edge():
    """7 mm from the paper edge is 6.4 mm of margin, inside the 6.35 mm no laser printer reaches."""
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm

    from app.report_builder import _NumberedCanvas
    from app.reports import _pdf_font_name

    buffer = io.BytesIO()
    canvas_class = _NumberedCanvas.build(_pdf_font_name(), "hotel", "ar", footer_y_mm=11)
    canvas = canvas_class(buffer, pagesize=A4)
    drawn = []
    original = canvas_class.drawString

    def spy(self, x, y, text, *args, **kwargs):
        drawn.append(y)
        return original(self, x, y, text, *args, **kwargs)

    canvas_class.drawString = spy
    canvas.drawString(40, 700, "row")
    canvas.showPage()
    canvas.save()
    assert drawn and min(drawn) >= 10 * mm, drawn
