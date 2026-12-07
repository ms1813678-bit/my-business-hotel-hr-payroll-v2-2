"""The payslip, employee card and payroll register workbooks carry the logo, and the register is one landscape sheet.

Decision: Main, 5 Dec 2026 (relaying the owner's defect list) - the payslip, employee card and payroll
register .xlsx had no logo, and the register printed on two pages; it must print on one page, landscape.
Synthetic data only (payslip factory).
"""
import io
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.employee_card_pdf import build_employee_card_xlsx
from app.models import Employee, PayrollItem, PayrollRun
from app.payroll_register import build_payroll_register_xlsx
from app.payslip import build_payslip_xlsx
from tests.test_payslip import factory  # noqa: F401


def _payslip(db, language):
    run, item = db.scalar(select(PayrollRun)), db.scalar(select(PayrollItem))
    return build_payslip_xlsx(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                              datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc), language=language)


def _card(db, language):
    return build_employee_card_xlsx(db, db.scalar(select(Employee)),
                                    datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc), language=language,
                                    include_payroll=True)


def _register(db, language):
    return build_payroll_register_xlsx(db, db.scalar(select(PayrollRun)),
                                       datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc), language=language)


BUILDERS = {"payslip": _payslip, "card": _card, "register": _register}


@pytest.fixture()
def book(factory):  # noqa: F811
    def build(name, language):
        with factory() as db:
            payload = BUILDERS[name](db, language)
        return load_workbook(io.BytesIO(payload)).worksheets[0]

    return build


@pytest.mark.parametrize("name", sorted(BUILDERS))
@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_logo_sits_in_a1_beside_the_hotel_name(book, name, language):
    sheet = book(name, language)
    assert len(sheet._images) == 1, name
    anchor = sheet._images[0].anchor._from
    assert (anchor.row, anchor.col) == (0, 0)  # A1, beside the title on row 1
    ext = sheet._images[0].anchor.ext
    assert ext.height == 56 * 9525 and abs(ext.width / ext.height - 386 / 362) < 0.02
    assert sheet.row_dimensions[1].height >= 46  # tall enough for the 42 pt logo
    assert "M.Y. Business Hotel" in str(sheet["A1"].value)  # the title cell keeps its text


@pytest.mark.parametrize("name", ["payslip", "card"])  # the register is pinned below
@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_print_area_holds_the_whole_sheet_on_one_column(book, name, language):
    sheet = book(name, language)
    assert sheet.print_area and sheet.print_area.endswith(f"${sheet.max_row}")
    assert sheet.page_setup.orientation == "portrait"  # the paper these two had before the logo
    assert sheet.page_setup.fitToWidth == 1


def test_the_payslip_prints_one_page_wide_on_portrait_paper(book):
    """Batch 50 item 8 (Main, 7 Dec 2026): no Excel path is fitted onto one page tall. A single payslip still fits
    one page because its rows fit, not because the sheet is squeezed to make them."""
    sheet = book("payslip", "ar")
    assert (sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight) == (1, 0)
    assert sheet.print_area and sheet.print_area.endswith(f"${sheet.max_row}")


def test_the_employee_card_keeps_its_portrait_pages(book):
    sheet = book("card", "ar")
    assert (sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight) == (1, 0)  # one page wide, as tall as it needs


def test_the_register_prints_one_page_wide_on_landscape_paper(book):
    """Batch 50 item 8: the register used to fit 23 columns onto one sheet at about 26 percent, roughly 3pt."""
    sheet = book("register", "ar")
    assert sheet.page_setup.fitToWidth == 1 and sheet.page_setup.fitToHeight == 0  # one page wide, as tall as it needs
    assert int(sheet.page_setup.paperSize) == int(sheet.PAPERSIZE_A4)
    assert round(sheet.page_margins.left, 2) == 0.4
    assert sheet.sheet_view.rightToLeft is True
    assert sheet.print_title_rows  # the header block repeats if a long month still spills


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_no_logo_when_the_slot_is_empty(book, name, monkeypatch):
    import app.print_layout as print_layout
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", None)
    assert len(book(name, "ar")._images) == 0
