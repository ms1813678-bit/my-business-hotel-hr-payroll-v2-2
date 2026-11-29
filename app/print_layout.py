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


def print_logo_url() -> str | None:
    """URL of the approved print logo, or None while the slot is a placeholder."""
    return PRINT_LOGO_URL


_STATIC = Path(__file__).resolve().parent / "static"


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
#   "in_table": inside the table's print area, in the last column of title row 1 (row 1 is made
#               taller; no cell moves, the header stays on row 4), so it prints on page 1.
#   "outside":  print area is the table only; the logo floats beside it on screen, not on paper.
XLSX_LOGO_MODE = "in_table"


def place_xlsx_logo(sheet, *, title_row_logo: bool) -> bool:
    """Add the transparent logo to a finished sheet without moving any cell. True when added.

    Data sheets (title_row_logo False) always use the "outside" placement: their row 1 is the
    header and other code reads it.
    """
    logo = xlsx_logo()
    if logo is None:
        return False
    from openpyxl.utils import get_column_letter

    last_col, last_row = sheet.max_column, sheet.max_row
    if title_row_logo and XLSX_LOGO_MODE == "in_table" and last_col >= 2:
        sheet.add_image(logo, f"{get_column_letter(last_col)}1")
        sheet.row_dimensions[1].height = max(sheet.row_dimensions[1].height or 0, 38)
    else:
        sheet.print_area = f"A1:{get_column_letter(last_col)}{last_row}"
        sheet.add_image(logo, f"{get_column_letter(last_col + 2)}1")
    return True
