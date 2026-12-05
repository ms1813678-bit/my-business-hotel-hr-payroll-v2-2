"""Mo, 4 Dec 2026 22:40 (through Main): every printed and exported page is white, not beige, to save ink.

Header fills and the cream label and total cells stay. This pins the page fill of the three PDF builders that used to
paint the whole sheet cream, reading the colour operators out of the generated PDF itself.
"""
import base64
import pathlib
import re
import zlib
from datetime import datetime, timezone
from decimal import Decimal

from app import employee_card_pdf, payroll_register
from app.payslip import PAGE_BACKGROUND, build_payslip_pdf
from tests.test_payslip import factory, load_run_item  # noqa: F401

CREAM = (0.98, 0.973, 0.957)   # #FAF8F4
WHITE = (1.0, 1.0, 1.0)


def _fill_colours(pdf: bytes) -> list[tuple]:
    """Colour operators of every page content stream. ReportLab writes them ASCII85 then Flate."""
    colours = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        raw = match.group(1).strip()
        text = None
        for decoder in (lambda b: zlib.decompress(b),
                        lambda b: zlib.decompress(base64.a85decode(b, adobe=True)),
                        lambda b: base64.a85decode(b, adobe=True)):
            try:
                text = decoder(raw)
                break
            except Exception:
                continue
        if text is None:
            continue
        for op in re.finditer(rb"([\d.]+) ([\d.]+) ([\d.]+) rg", text):
            colours.append(tuple(round(float(value), 3) for value in op.groups()))
    return colours


def test_the_three_page_fills_are_white():
    assert PAGE_BACKGROUND == "#FFFFFF"
    assert payroll_register.PAGE_BACKGROUND == "#FFFFFF"
    assert employee_card_pdf.PAGE_BACKGROUND == "#FFFFFF"


def test_the_payslip_page_is_white_not_cream(factory, tmp_path):
    run, item = load_run_item(factory)
    pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc))
    colours = _fill_colours(pdf)
    # A per-test temporary path: the suite must not write to a fixed Unix location.
    (tmp_path / "payslip_white.pdf").write_bytes(pdf)
    assert WHITE in colours
    assert CREAM not in colours


def test_the_web_print_sheet_is_white():
    css = (pathlib.Path(__file__).resolve().parents[1] / "app" / "static" / "app.css").read_text(encoding="utf-8")
    print_block = css[css.rindex("@media print"):]
    assert "background: #fff !important" in print_block
    assert ".totals-row" not in print_block       # the approved cream total cells keep their colour
