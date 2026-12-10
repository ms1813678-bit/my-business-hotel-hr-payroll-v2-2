"""Excel reports: the logo sits in A1 beside the title, on the title's side, and the page prints one page wide."""
from openpyxl import Workbook

import app.print_layout
from app.print_layout import place_xlsx_logo


def _sheet(rtl):
    wb = Workbook()
    ws = wb.active
    ws.sheet_view.rightToLeft = rtl
    ws.append(["title"])
    ws.append(["period"])
    ws.append([])
    ws.append(["c%d" % i for i in range(10)])
    ws.append(list(range(10)))
    return ws


def test_logo_is_in_a1_with_the_title_on_both_directions():
    for rtl, side in ((True, "right"), (False, "left")):
        ws = _sheet(rtl)
        assert place_xlsx_logo(ws, title_row_logo=True)
        anchor = ws._images[0].anchor
        assert anchor == "A1"
        assert ws["A1"].alignment.horizontal == side
        assert ws["A1"].alignment.indent > 0
        assert ws.row_dimensions[1].height >= 40
        assert ws["A4"].value == "c0"  # the header stays on row 4


def test_print_setup_is_one_page_wide_with_the_title_rows_repeated():
    ws = _sheet(True)
    place_xlsx_logo(ws, title_row_logo=True)
    assert ws.sheet_properties.pageSetUpPr.fitToPage is True
    assert (ws.page_setup.fitToWidth, ws.page_setup.fitToHeight) == (1, 0)
    assert ws.page_setup.orientation == "landscape"
    assert ws.print_title_rows == "$1:$4"
    assert ws.print_area.endswith("$J$5")


def test_a_sheet_with_no_logo_still_gets_its_page_setup(monkeypatch):
    """PRINT-1 (Main 9 Dec 2026): the function returned as soon as the logo was missing, before any page setup, so
    every Excel report printed on Letter with the default margins, no repeated header rows and no print area. The
    page setup is owed to the sheet whatever the picture does."""
    monkeypatch.setattr(app.print_layout, "xlsx_logo", lambda height_px=48: None)
    ws = _sheet(True)
    assert place_xlsx_logo(ws, title_row_logo=True) is False
    assert not ws._images
    assert ws.page_setup.paperSize == 9            # A4
    assert ws.sheet_properties.pageSetUpPr.fitToPage is True
    assert (ws.page_setup.fitToWidth, ws.page_setup.fitToHeight) == (1, 0)
    assert ws.print_title_rows == "$1:$4"
    assert ws.print_area.endswith("$J$5")


def test_a_data_sheet_with_no_logo_repeats_its_header_row(monkeypatch):
    """The data-sheet placement repeats row 1 on every page; without a logo that was lost too."""
    monkeypatch.setattr(app.print_layout, "xlsx_logo", lambda height_px=48: None)
    ws = _sheet(False)
    assert place_xlsx_logo(ws, title_row_logo=False) is False
    assert ws.print_title_rows == "$1:$1"
    assert ws.sheet_properties.pageSetUpPr.fitToPage is True
    assert ws.print_area.endswith("$J$5")
