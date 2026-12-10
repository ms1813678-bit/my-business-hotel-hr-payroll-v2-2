"""The Arabic lam+alef pair prints as the ligature it is, not as two letters with a gap.

Mo reported «ل ا غير» on the payslip words line (11 Dec 2026, relayed by the coordinator). The text was clean: plain
U+0644 U+0627, no separator. The cause was the shaper configuration: `_arabic_reshaper` was built with
`support_ligatures: False`, an explicit setting that arrived inside the 22 Nov 2026 reports-redesign commit
(32622fd7) whose message is about report screens and says nothing about shaping. The module-level `reshape` call it
replaced used the package default, which keeps ligatures on. With them off the shaper emits the two contextual forms
and ReportLab draws them apart.

Two functions shape Arabic for drawing, and both take that one shaper object:
  * `app.reports._pdf_cell` draws every PDF table and paragraph (payslip, payroll register, report exports).
  * `app.form_layout._visual` draws the salary advance request sheet on the canvas.
The clearance, work-start receipt and salary certificate are HTML print pages and a DOCX, not ReportLab documents, so
they never took this setting: their shaping belongs to the browser or Word.

The PDF checks read the built file back with pdftotext, so they fail if the shaping is lost anywhere between the text
and the page. The Linux CI job installs poppler-utils for exactly this kind of check.
"""
import shutil
import subprocess
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from test_g8f_print_logo_everywhere import _factory, _payslip

from app.models import PayrollRun

LIGATURE = "\ufefb"          # ARABIC LIGATURE LAM WITH ALEF ISOLATED FORM
LAM_INITIAL = "\ufedf"       # the form the shaper emits for lam when it does not join an alef; only the shaped
                             # string is checked for its absence, since ordinary words carry it legitimately
WORDS_LINE = "فقط ستة آلاف لا غير"


def _pdf_text(pdf: bytes, tmp_path) -> str:
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is not installed here; the Linux CI job installs poppler-utils")
    path = tmp_path / "document.pdf"
    path.write_bytes(pdf)
    # encoding="utf-8" is not optional: on Windows text=True decodes with cp1252, the reader thread dies on the
    # Arabic bytes and stdout comes back None, which fails the assertions with a TypeError instead of a result
    # (Windows shard 149579007828, 11 Dec 2026).
    return subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                          check=True, capture_output=True, text=True, encoding="utf-8", errors="strict").stdout


def test_the_pdf_cell_builds_the_ligature():
    from app.reports import _pdf_cell
    shaped = _pdf_cell(WORDS_LINE)
    assert LIGATURE in shaped
    assert LAM_INITIAL not in shaped


def test_the_form_canvas_shapes_the_same_way():
    from app.form_layout import _visual
    shaped = _visual(WORDS_LINE)
    assert LIGATURE in shaped
    assert LAM_INITIAL not in shaped


def test_the_payslip_pdf_carries_the_ligature(tmp_path):
    _engine, factory = _factory()
    with factory() as db:
        text = _pdf_text(_payslip(db), tmp_path)
    assert LIGATURE in text


def test_the_payroll_register_pdf_carries_the_ligature(tmp_path):
    from app.payroll_register import build_payroll_register_pdf
    _engine, factory = _factory()
    with factory() as db:
        run = db.scalar(select(PayrollRun))
        pdf = build_payroll_register_pdf(db, run, datetime.now(UTC), language="ar")
    text = _pdf_text(pdf, tmp_path)
    assert LIGATURE in text


def test_the_report_pdf_carries_the_ligature(tmp_path):
    """The third document, the custom report export: same drawing function, different table layout and font size."""
    from test_g8f_print_logo_everywhere import _custom
    _engine, factory = _factory()
    with factory() as db:
        text = _pdf_text(_custom(db), tmp_path)
    assert LIGATURE in text
