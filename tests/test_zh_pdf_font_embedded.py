"""Chinese PDFs embed their font. Before, they named the Adobe font STSong-Light without embedding it, so the text
showed only if the viewer substituted a Chinese font. Synthetic data, real PDF builders."""
import re
from datetime import date, datetime, timezone

from app.payroll_workflow import payment_totals, recompute_payroll_item
from sqlalchemy.orm import Session

from app.payslip import build_payslip_pdf
from app.report_builder import build_custom_pdf
from app.reports import build_hr_pdf
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly  # noqa: F401
from tests.pdf_text_probe import text_by_font
from tests.test_leave_cash_out import payroll
from tests.test_report_builder import _db, _november_selection, _seed


def _fonts(pdf: bytes):
    return re.findall(rb"/BaseFont\s*/(\S+)", pdf)


def _assert_embedded_cjk(pdf: bytes):
    names = _fonts(pdf)
    assert any(re.fullmatch(rb"[A-Z]{6}\+DroidSansFallback", n) for n in names), names
    assert not any(b"STSong" in n for n in names), names
    assert b"/FontFile2" in pdf
    assert len(pdf) < 1_500_000   # subset only, not the whole 4 MB font


def _assert_digits_and_latin_not_blanked(pdf: bytes):
    """The bundled Chinese font has no digits or Latin letters. Text it draws must be Chinese only, and the digits must be
    drawn by the other embedded font (decoded from the PDF's own ToUnicode tables)."""
    drawn = text_by_font(pdf)
    cjk = "".join(t for name, t in drawn.items() if "DroidSansFallback" in name)
    other = "".join(t for name, t in drawn.items() if "DroidSansFallback" not in name)
    assert cjk and not re.search(r"[A-Za-z0-9]", cjk), cjk[:200]
    assert re.search(r"\d", other), other[:200]


def test_zh_payslip_embeds_the_chinese_font(monthly):
    db, e, kinds, args = monthly
    run, item = payroll(db, e, status="draft")
    recompute_payroll_item(item, run); db.flush()
    pdf = build_payslip_pdf(run, item, payment_totals(db, item), datetime.now(timezone.utc), language="zh")
    _assert_embedded_cjk(pdf)
    _assert_digits_and_latin_not_blanked(pdf)
    # Digits and Latin use the other font: the Arabic font the program carries (IBM Plex Sans Arabic, bundled since 15 Dec 2026) and,
    # when that file is missing, the first device font found (Arial or Tahoma on Windows, DejaVu or Liberation on Linux).
    assert any(re.search(rb"DejaVu|Arial|Tahoma|Liberation|IBMPlexSansArabic|IBM Plex Sans Arabic|Plex|MYHotelArabicBundled", n) for n in _fonts(pdf)), _fonts(pdf)


def test_ar_payslip_embeds_the_chinese_font_for_its_bilingual_labels(monthly):
    """Mo's approved payslip preview (4 Dec 2026) prints the Chinese line under every Arabic label, so the Arabic
    payslip must embed the Chinese font. The earlier pin asserted the opposite, from before that preview."""
    db, e, kinds, args = monthly
    run, item = payroll(db, e, status="draft")
    recompute_payroll_item(item, run); db.flush()
    pdf = build_payslip_pdf(run, item, payment_totals(db, item), datetime.now(timezone.utc), language="ar")
    assert b"DroidSansFallback" in pdf


def test_en_payslip_does_not_pull_in_the_chinese_font(monthly):
    db, e, kinds, args = monthly
    run, item = payroll(db, e, status="draft")
    recompute_payroll_item(item, run); db.flush()
    pdf = build_payslip_pdf(run, item, payment_totals(db, item), datetime.now(timezone.utc), language="en")
    assert b"DroidSansFallback" not in pdf


def test_zh_hr_report_embeds_the_chinese_font(monthly):
    db, e, kinds, args = monthly
    pdf = build_hr_pdf(db, date(2026, 1, 1), date(2026, 3, 31), language="zh")
    _assert_embedded_cjk(pdf)
    _assert_digits_and_latin_not_blanked(pdf)


def test_zh_custom_report_embeds_the_chinese_font_and_keeps_its_digits():
    engine = _db()
    with Session(engine) as db:
        _seed(db)
        pdf = build_custom_pdf(db, _november_selection(), language="zh")
    _assert_embedded_cjk(pdf)
    _assert_digits_and_latin_not_blanked(pdf)
