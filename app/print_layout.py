"""Print layout skeleton: the logo slot for printed pages.

The slot shows the transparent logo drawing only (no white box), as the owner
asked in his own message of 29 Nov 2026 22:30 (relayed by the coordinator): use
only the logo drawing. ``hotel-logo-print-approved.png`` has a white edge and is
NOT used for print. Set ``PRINT_LOGO_URL`` to ``None`` to get the empty
placeholder box back.
"""
from __future__ import annotations

from pathlib import Path

PRINT_LOGO_URL: str | None = "/static/hotel-logo-transparent.png"

# The navy band of the request forms, the clearance sheet and the work-start receipt carries the logo on its white
# rounded plate (Mo, 5 Dec 2026, through Main 18:55): the drawing alone sinks into the dark band. The certificates
# keep PRINT_LOGO_URL.
BAND_LOGO_URL: str | None = "/static/hotel-logo-print-approved.png"


def print_logo_url() -> str | None:
    """URL of the approved print logo, or None while the slot is a placeholder."""
    return PRINT_LOGO_URL


_STATIC = Path(__file__).resolve().parent / "static"


def band_logo_url() -> str | None:
    """URL of the logo drawn inside the navy band, or None when the file is missing."""
    url = BAND_LOGO_URL
    if not url or not url.startswith("/static/"):
        return None
    return url if (_STATIC / url[len("/static/"):]).is_file() else None


def logo_file_path() -> Path | None:
    """File behind PRINT_LOGO_URL when it is a /static path that exists, else None."""
    url = print_logo_url()
    if not url or not url.startswith("/static/"):
        return None
    path = (_STATIC / url[len("/static/"):]).resolve()
    if _STATIC.resolve() not in path.parents or not path.is_file():
        return None
    return path


def pdf_logo(align: str = "RIGHT", height_mm: float = 14.0) -> list:
    """Logo flowables (image + small gap) for the top of a PDF story; [] when the slot is empty.

    The PNG is transparent, so it sits on the paper with no box around it.
    """
    path = logo_file_path()
    if path is None:
        return []
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, Spacer

    width_px, height_px = ImageReader(str(path)).getSize()
    height = height_mm * mm
    image = Image(str(path), width=height * width_px / height_px, height=height, mask="auto")
    image.hAlign = align
    return [image, Spacer(1, 2 * mm)]


def xlsx_logo(height_px: int = 48):
    """openpyxl Image of the transparent logo scaled to ``height_px``; None when the slot is empty."""
    path = logo_file_path()
    if path is None:
        return None
    from openpyxl.drawing.image import Image

    image = Image(str(path))
    ratio = image.width / image.height
    image.height = height_px
    image.width = round(height_px * ratio)
    return image


# Where the logo goes in an Excel report sheet.
#   "in_table": inside the table's print area, in cell A1 beside the title (the title cell is indented
#               to leave room, on the same side as the title: right in a right-to-left sheet, left
#               otherwise). Row 1 is made taller; no cell moves, the header stays on row 4.
#   "outside":  print area is the table only; the logo floats beside it on screen, not on paper.
XLSX_LOGO_MODE = "in_table"
XLSX_TITLE_ROW_HEIGHT_PT = 46
XLSX_TITLE_LOGO_HEIGHT_PX = 56
XLSX_TITLE_INDENT = 8


def display_width(text) -> float:
    """Rough Excel column-width units for a cell string: Latin 1.0, Arabic 0.62, CJK 1.7."""
    total = 0.0
    for char in str(text):
        code = ord(char)
        if 0x0600 <= code <= 0x06FF or 0x0750 <= code <= 0x077F or 0xFB50 <= code <= 0xFEFF:
            total += 0.62
        elif code >= 0x2E80:
            total += 1.7
        else:
            total += 1.0
    return total


def wrapped_lines(text, usable: float) -> int:
    """How many wrapped lines a cell needs at this width, breaking on spaces like Excel does."""
    lines, current = 1, 0.0
    for word in str(text).split():
        width = display_width(word)
        if current and current + 1 + width > usable:
            lines += 1
            current = width
        else:
            current += (1 if current else 0) + width
    return lines


def _fit_to_one_page_wide(sheet, repeat_rows: str, one_page: bool = False, orientation: str = "landscape") -> None:
    """One page wide, with the title rows on every page.

    ``one_page`` also fits the sheet on a single page tall (the payroll register: one sheet, landscape).
    ``orientation`` is "landscape" for the wide report tables and "portrait" for the single-column
    documents (payslip, employee card), which keep the paper they had before the logo was added.
    """
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    # A hotel prints A4: every exported workbook asks for A4 rather than the Letter default openpyxl writes
    # (Main, 7 Dec 2026).
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.orientation = orientation
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 1 if one_page else 0
    sheet.print_title_rows = repeat_rows


def place_xlsx_logo(sheet, *, title_row_logo: bool, title_rows: str = "1:4", one_page: bool = False,
                    orientation: str = "landscape") -> bool:
    """Add the transparent logo to a finished sheet without moving any cell. True when added.

    Data sheets (title_row_logo False) always use the "outside" placement: their row 1 is the
    header and other code reads it. ``title_rows`` are the rows repeated on every printed page.
    """
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter

    last_col, last_row = sheet.max_column, sheet.max_row
    in_table = title_row_logo and XLSX_LOGO_MODE == "in_table" and last_col >= 2
    logo = xlsx_logo(XLSX_TITLE_LOGO_HEIGHT_PX if in_table else 48)
    if logo is None:
        return False
    rtl = bool(sheet.sheet_view.rightToLeft)
    if in_table:
        sheet.add_image(logo, "A1")
        sheet.row_dimensions[1].height = max(sheet.row_dimensions[1].height or 0, XLSX_TITLE_ROW_HEIGHT_PT)
        title = sheet["A1"]
        title.alignment = Alignment(horizontal="right" if rtl else "left", vertical="center",
                                    indent=XLSX_TITLE_INDENT)
        sheet.print_area = f"A1:{get_column_letter(last_col)}{last_row}"
        _fit_to_one_page_wide(sheet, title_rows, one_page, orientation)
    else:
        sheet.print_area = f"A1:{get_column_letter(last_col)}{last_row}"
        sheet.add_image(logo, f"{get_column_letter(last_col + 2)}1")
        _fit_to_one_page_wide(sheet, "1:1")
    return True
