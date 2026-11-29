"""Patch C2 wrap-mode fix: detail-table cell styles must wrap at word level,
not with CJK character wrapping. Arabic cell text is pre-shaped into visual
order (app.reports._pdf_cell), so CJK char-wrap splits words mid-glyph
(observed: 'موظف' rendered as 'موظ' + 'ف', in ZH documents too). Word-level
wrap is safe for Chinese as well: unspaced Han runs still split at the line
edge through ReportLab's splitLongWords fallback.

Known limit (documented, not fixed here): when a long Arabic name wraps to
multiple lines, the lines appear tail-first (the name's last words on the
first line), because cells are shaped into visual order before wrapping and
ReportLab then fills lines from the start of the visual string. Tracked as
the C3 question for Mo.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.report_builder as rb
from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.report_builder import ReportSelection

LONG_NAME = "موظف اختبار الحالة الحدية G8F"


def _factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="G8W قسم", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(
            code="G8W-0003", full_name=LONG_NAME,
            department_id=dept.id, position="موظف", hire_date=date(2025, 1, 1),
            status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(emp)
        db.flush()
        run = PayrollRun(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            pay_date=date(2026, 12, 5), status="approved", created_by="g8w",
        )
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=emp.id,
            employee_name_snapshot=emp.full_name, employee_code_snapshot=emp.code,
            department_name_snapshot=dept.name, position_snapshot="موظف",
            salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
            daily_hours=Decimal("8"), net_pay=Decimal("6000"),
        ))
    return engine, factory


def _cell_styles(monkeypatch, build, languages):
    """Capture the *Cell ParagraphStyle objects a builder creates per language.
    report_builder imports ParagraphStyle function-locally, so patch the source."""
    captured = {}
    import reportlab.lib.styles as styles_mod

    real_style = styles_mod.ParagraphStyle

    for language in languages:

        def spy(name, _lang=language, **kwargs):
            style = real_style(name, **kwargs)
            if name.endswith("Cell"):
                captured.setdefault(_lang, {})[name] = style
            return style

        monkeypatch.setattr(styles_mod, "ParagraphStyle", spy)
        build(language)
        monkeypatch.undo()
    return captured


def _line_chunks(paragraph, width):
    """Whitespace-separated chunks of each wrapped line of a laid-out Paragraph.
    blPara lines are (extra_space, words) tuples of plain strings or Frags."""
    paragraph.wrap(width, 10000)
    chunks = []
    for line in paragraph.blPara.lines:
        words = line[1] if isinstance(line, tuple) else line.words
        for word in words:
            text = word if isinstance(word, str) else getattr(word, "text", "")
            chunks.extend(piece for piece in text.split() if piece)
    return chunks


def test_monthly_cell_style_wrap_mode_per_language(monkeypatch):
    engine, factory = _factory()

    def build(language):
        with factory() as db:
            rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language=language)

    captured = _cell_styles(monkeypatch, build, ("ar", "en", "zh"))
    Base.metadata.drop_all(engine)
    engine.dispose()
    assert captured["ar"]["MRCell"].wordWrap is None
    assert captured["en"]["MRCell"].wordWrap is None
    assert captured["zh"]["MRCell"].wordWrap is None


def test_custom_cell_style_wrap_mode_per_language(monkeypatch):
    engine, factory = _factory()

    def build(language):
        with factory() as db:
            selection = ReportSelection()
            selection.report_type = "payroll"
            selection.period_choice = "custom"
            selection.start_date = date(2026, 11, 1)
            selection.end_date = date(2026, 11, 30)
            selection.fields = ["emp_name", "emp_code", "pay_net"]
            rb.build_custom_pdf(db, selection, language=language)

    captured = _cell_styles(monkeypatch, build, ("ar", "en", "zh"))
    Base.metadata.drop_all(engine)
    engine.dispose()
    assert captured["ar"]["RPCell"].wordWrap is None
    assert captured["en"]["RPCell"].wordWrap is None
    assert captured["zh"]["RPCell"].wordWrap is None


def _width_that_forces_wrapping(visual, style, cap):
    """Column width for the wrap checks, measured with the font the report really uses.
    Windows picks Arial, Linux DejaVu; the same name is about 100 pt wide in DejaVu and about 81 pt in
    Arial, so a fixed width calibrated on one font does not force a wrap on the other. The cap is the
    real column share; the width is never wider than that and always narrower than the whole name."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    total = stringWidth(visual, style.fontName, style.fontSize)
    widest = max(stringWidth(token, style.fontName, style.fontSize) for token in visual.split())
    return max(widest * 1.1, min(cap, total * 0.8))


def _cjk_width(visual, style, cap):
    """A column narrower than the widest word of the name, so CJK character wrapping has to cut inside it
    (cap 91.5 pt is the old fixed width; measured per font because Arial is narrower than DejaVu)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    widest = max(stringWidth(token, style.fontName, style.fontSize) for token in visual.split())
    return min(cap, widest * 0.6)


def test_arabic_name_wraps_at_word_boundaries(monkeypatch):
    """Behavior: a long Arabic name laid out with the real monthly cell style
    at the A4 9-column share must break between words, never inside one."""
    from app.reports import _pdf_cell

    engine, factory = _factory()

    def build(language):
        with factory() as db:
            rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language=language)

    captured = _cell_styles(monkeypatch, build, ("ar",))
    Base.metadata.drop_all(engine)
    engine.dispose()
    from reportlab.platypus import Paragraph

    visual_tokens = set(_pdf_cell(LONG_NAME).split())
    paragraph = Paragraph(_pdf_cell(LONG_NAME), captured["ar"]["MRCell"])
    # 81.5 pt is the 33mm floor minus cell padding; the width is capped there and measured per font.
    chunks = _line_chunks(paragraph, _width_that_forces_wrapping(_pdf_cell(LONG_NAME), captured["ar"]["MRCell"], 81.5))
    assert len(paragraph.blPara.lines) > 1  # the name does wrap
    assert all(chunk in visual_tokens for chunk in chunks)


def test_zh_cell_style_still_breaks_long_chinese(monkeypatch):
    """Regression guard for dropping CJK mode: a long unspaced Chinese string
    laid out with the real zh monthly cell style must still wrap to multiple
    lines (splitLongWords fallback), not overflow the cell."""
    engine, factory = _factory()

    def build(language):
        with factory() as db:
            rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language=language)

    captured = _cell_styles(monkeypatch, build, ("zh",))
    Base.metadata.drop_all(engine)
    engine.dispose()
    from reportlab.platypus import Paragraph

    paragraph = Paragraph("本节仅显示已批准数据，不统计尚未处理的记录。", captured["zh"]["MRCell"])
    paragraph.wrap(60, 10000)
    assert len(paragraph.blPara.lines) > 1


def test_cjk_mode_would_split_mid_word():
    """Sensitivity control: the same content under CJK wrap does split a word,
    so the boundary test above cannot pass vacuously."""
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.platypus import Paragraph

    from app.reports import _pdf_cell, _pdf_font_name

    style = ParagraphStyle(
        "CJKRef", parent=getSampleStyleSheet()["BodyText"],
        fontName=_pdf_font_name(), fontSize=7.5, leading=9.5,
        alignment=TA_RIGHT, wordWrap="CJK",
    )
    visual_tokens = set(_pdf_cell(LONG_NAME).split())
    paragraph = Paragraph(_pdf_cell(LONG_NAME), style)
    # CJK splits inside a word once the column is narrower than its widest word (measured per font).
    chunks = _line_chunks(paragraph, _cjk_width(_pdf_cell(LONG_NAME), style, 91.5))
    assert any(chunk not in visual_tokens for chunk in chunks)
