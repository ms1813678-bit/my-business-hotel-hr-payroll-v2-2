"""Excel reports: the logo sits in A1 beside the title, on the title's side, and the page prints one page wide."""
from openpyxl import Workbook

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
