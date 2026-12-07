"""Batch 50: an Arabic paragraph at a page boundary moves whole to the next page, and one that cannot fit any page is
refused with the approved sentence instead of failing the request.

The split behaviour this file first pinned was rejected (Main, 7 Dec 2026): the paragraph must move whole, and the
LayoutError a paragraph taller than a page produces must reach the clerk as the approved refusal, not as a 500.
"""
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path

import pytest
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer

from app import reports


ARABIC = "تشهد إدارة الفندق بأن السيد محمد حسني يعمل لدينا بالفندق اعتبارا من تاريخ سابق "


def _arabic_paragraph(repeat=20):
    style = getSampleStyleSheet()["BodyText"]
    return reports._cell_paragraph(reports._pdf_cell(ARABIC * repeat), style)


def test_an_arabic_paragraph_moves_whole_instead_of_splitting():
    paragraph = _arabic_paragraph()
    paragraph.wrap(160 * mm, 400 * mm)
    assert paragraph.split(160 * mm, 40 * mm) == [], "an Arabic paragraph moves whole to the next page"


def test_the_whole_paragraph_lands_on_the_next_page():
    """A paragraph that would split at a page boundary appears complete on the following page."""
    paragraph = _arabic_paragraph()
    path = Path(tempfile.mkdtemp()) / "boundary.pdf"
    frame_pt = 685.89  # SimpleDocTemplate default A4 frame height incl. padding
    filler = (frame_pt - 8 * 9.5) / mm  # room for a few lines only, so a splitting paragraph would split here
    SimpleDocTemplate(str(path)).build([Spacer(1, filler * mm), paragraph])
    pages = []
    for page in (1, 2):
        pages.append(subprocess.run(
            ["pdftotext", "-f", str(page), "-l", str(page), str(path), "-"],
            capture_output=True, text=True, encoding="utf-8",
        ).stdout.strip())
    assert pages[0] == "", "nothing of the paragraph may stay on the first page"
    assert pages[1] != "", "the whole paragraph is on the second page"


def test_a_paragraph_taller_than_a_page_is_refused_with_the_approved_sentence():
    """It cannot fit any page, so it is refused - not a server error and not a silently dropped paragraph."""
    paragraph = _arabic_paragraph(repeat=120)
    assert paragraph.wrap(160 * mm, 686) and paragraph.height > 686, "the fixture must be taller than a page"
    with pytest.raises(ValueError, match="تعذر إكمال العملية"):
        reports.build_document(SimpleDocTemplate(BytesIO()), [paragraph])
