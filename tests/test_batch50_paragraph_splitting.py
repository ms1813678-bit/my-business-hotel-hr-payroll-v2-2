"""Batch 50 item 9: an Arabic paragraph splits across pages, and a payslip row is measured inside its padding."""
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate

from app import reports


ARABIC = "تشهد إدارة الفندق بأن السيد محمد حسني يعمل لدينا بالفندق اعتبارا من تاريخ سابق "


def _long_arabic_paragraph():
    style = getSampleStyleSheet()["BodyText"]
    text = reports._pdf_cell(ARABIC * 20)
    return reports._cell_paragraph(text, style)


def test_an_arabic_paragraph_splits_instead_of_moving_whole():
    paragraph = _long_arabic_paragraph()
    paragraph.wrap(160 * mm, 400 * mm)
    parts = paragraph.split(160 * mm, 40 * mm)
    assert len(parts) == 2, "an Arabic paragraph must split, not move whole to the next page"


def test_an_arabic_paragraph_taller_than_the_page_still_builds():
    """The split refusal was the root of the LayoutError class: a paragraph taller than a page could not be laid out."""
    from io import BytesIO

    buffer = BytesIO()
    SimpleDocTemplate(buffer).build([_long_arabic_paragraph()])
    assert buffer.getvalue().startswith(b"%PDF")
