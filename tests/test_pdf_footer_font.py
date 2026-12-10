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
