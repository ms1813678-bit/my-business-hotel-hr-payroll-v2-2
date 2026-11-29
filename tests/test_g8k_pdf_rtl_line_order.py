"""PDF line order for wrapped Arabic cells (patch K).

Scope source: the owner's own channel message at 29 Nov 2026 08:56:37 (phone
message "1 وده في pdf بس"), relayed by the coordinator: option B (break the
lines in logical order and draw them in reading order), PDF only, Excel and
HTML untouched. This docstring records the source; it is not itself authority.

Arabic cell text is pre-shaped to visual order before layout, so a wrapped
Arabic cell used to put the END of the name on the first line: أحمد محمد عبد
الرحمن rendered as line 1 "محمد عبد الرحمن", line 2 "أحمد". The cell paragraphs
now draw their wrapped lines in reading order, and these tests read the lines
back out of a real PDF with pdftotext, so they measure what a reader sees.
"""
import shutil
import os
import subprocess
import tempfile
import unicodedata

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

from app.reports import _cell_paragraph, _pdf_cell, _pdf_font_name

pytestmark = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="pdftotext is needed to read the rendered PDF back"
)

NAMES = [
    "أحمد محمد عبد الرحمن",                 # 4 words
    "أحمد محمد عبد الرحمن السيد",           # 5 words
    "أحمد محمد عبد الرحمن السيد إبراهيم",   # 6 words
]


def _style():
    style = getSampleStyleSheet()["BodyText"].clone("cell")
    style.fontName = _pdf_font_name()
    style.fontSize = 7.5
    style.leading = 9.5
    style.wordWrap = None
    return style


def _wrap_width_mm(name):
    """Cell width that forces the name onto 2+ lines at word boundaries in whatever font is in use
    (Arial on Windows is narrower than DejaVu on Linux, so a fixed width cannot be used)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    style = _style()
    visual = _pdf_cell(name)
    widths = [stringWidth(t, style.fontName, style.fontSize) for t in visual.split()]
    total = stringWidth(visual, style.fontName, style.fontSize)
    inner = max(max(widths) * 1.05, total * 0.6)
    return (inner + 12) / mm  # + default 6 pt cell padding on each side


def _render_lines(paragraph, width_mm=25):
    path = os.path.join(tempfile.gettempdir(), f"g8k-rtl-{abs(hash(paragraph.text))}.pdf")
    doc = SimpleDocTemplate(path, pagesize=A4)
    table = Table([[paragraph]], colWidths=[width_mm * mm])
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    doc.build([table])
    out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    # pdftotext returns the shaped presentation forms; NFKC maps them back to
    # the base letters so the words can be compared with the logical name.
    normalized = unicodedata.normalize("NFKC", out)
    clean = (line.replace("\u202b", "").replace("\u202c", "").strip() for line in normalized.splitlines())
    return [line for line in clean if line]


@pytest.mark.parametrize("name", NAMES)
def test_wrapped_arabic_cell_reads_in_reading_order(name):
    lines = _render_lines(_cell_paragraph(_pdf_cell(name), _style()), _wrap_width_mm(name))
    assert len(lines) > 1, "the name should wrap in the narrowed cell"
    assert " ".join(lines).split() == name.split()


@pytest.mark.parametrize("name", NAMES)
def test_first_line_holds_the_beginning_of_the_name(name):
    lines = _render_lines(_cell_paragraph(_pdf_cell(name), _style()), _wrap_width_mm(name))
    assert name.split()[0] in lines[0]
    assert name.split()[-1] not in lines[0]


@pytest.mark.parametrize("name", NAMES)
def test_plain_paragraph_still_shows_the_old_reversed_order(name):
    """Control: the unwrapped Paragraph path is what the fix replaces, so this
    proves the tests above would fail without it."""
    lines = _render_lines(Paragraph(_pdf_cell(name), _style()), _wrap_width_mm(name))
    assert " ".join(lines).split() != name.split()
    assert name.split()[-1] in lines[0]


def test_english_cells_are_not_touched():
    text = "Sweep Employee With A Deliberately Long English Name For Wrapping"
    rtl_lines = _render_lines(_cell_paragraph(text, _style()))
    plain_lines = _render_lines(Paragraph(text, _style()))
    assert rtl_lines == plain_lines
    assert " ".join(rtl_lines).split() == text.split()


def test_only_arabic_gets_the_rtl_paragraph():
    assert isinstance(_cell_paragraph(_pdf_cell("أحمد محمد"), _style()), Paragraph)
    assert type(_cell_paragraph(_pdf_cell("أحمد محمد"), _style())) is not Paragraph
    assert type(_cell_paragraph("Sweep Employee", _style())) is Paragraph


def _long_arabic_words(count=200):
    # distinct three-letter words so the page text can be checked word by word
    letters = "بتثجحخدذرزسشصضطظعغفقكلمنهوي"
    return " ".join(
        letters[i % 27] + letters[(i // 27 + 3) % 27] + letters[(i * 7 + 5) % 27] for i in range(count)
    )


def _render_story(paragraph, filler_height_mm):
    from reportlab.platypus import Spacer

    path = os.path.join(tempfile.gettempdir(), f"g8k-split-{abs(hash(paragraph.text))}-{filler_height_mm}.pdf")
    doc = SimpleDocTemplate(path, pagesize=A4)
    doc.build([Spacer(1, filler_height_mm * mm), paragraph])
    pages = []
    for page in (1, 2, 3):
        out = subprocess.run(
            ["pdftotext", "-f", str(page), "-l", str(page), "-layout", path, "-"],
            capture_output=True, text=True, encoding="utf-8",
        ).stdout
        norm = unicodedata.normalize("NFKC", out).replace("\u202b", "").replace("\u202c", "")
        pages.append(norm)
    return pages


def test_arabic_paragraph_at_a_page_boundary_moves_whole_and_stays_in_order():
    """A multi-line Arabic paragraph with room for 2+ lines on the first page
    must not split: it moves whole to page 2, in reading order."""
    words = _long_arabic_words().split()
    text = _pdf_cell(" ".join(words))
    style = _style()
    # Spacer leaves room for about 5 lines in the frame, so the paragraph
    # (more than 4 lines) would split if split() were allowed.
    frame_pt = 685.89  # SimpleDocTemplate default A4 frame height incl. padding
    filler = (frame_pt - 6 * 9.5) / mm
    pages = _render_story(_cell_paragraph(text, style), filler)
    assert pages[0].strip() == "", "paragraph should not start on page 1 (no split)"
    got = " ".join(pages[1].split()).split()
    assert got == words, "all words present once, in reading order, on the same page"


def test_rtl_paragraph_split_returns_nothing():
    para = _cell_paragraph(_pdf_cell(_long_arabic_words()), _style())
    assert para.split(100, 20) == []
