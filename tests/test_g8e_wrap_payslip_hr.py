"""Patch E: payslip (PSCell) and manual HR report (MYReportCell) cell styles
get the same word-level wrap fix as C2 (they character-wrapped pre-shaped
Arabic mid-word under wordWrap="CJK"). Same spy + boundary pattern as
tests/test_g8j_wrap_mode.py.
"""
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun

LONG_NAME = "موظف اختبار الحالة الحدية الطويلة جدا G8F"


def _factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="G8E قسم", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(
            code="G8E-0001", full_name=LONG_NAME,
            department_id=dept.id, position="موظف", hire_date=date(2025, 1, 1),
            status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(emp)
        db.flush()
        run = PayrollRun(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            pay_date=date(2026, 12, 5), status="approved", created_by="g8e2",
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


def _cell_styles(monkeypatch, build, languages, style_names):
    captured = {}
    import reportlab.lib.styles as styles_mod

    real_style = styles_mod.ParagraphStyle

    for language in languages:

        def spy(name, _lang=language, **kwargs):
            style = real_style(name, **kwargs)
            if name in style_names:
                captured.setdefault(_lang, {})[name] = style
            return style

        monkeypatch.setattr(styles_mod, "ParagraphStyle", spy)
        build(language)
        monkeypatch.undo()
    return captured


def _payslip_styles(monkeypatch, factory, languages):
    from app.payslip import build_payslip_pdf

    def build(language):
        with factory() as db:
            run = db.scalar(select(PayrollRun))
            item = db.scalar(select(PayrollItem))
            build_payslip_pdf(
                run, item, (Decimal("0"), item.net_pay, "unpaid"),
                datetime.now(timezone.utc), language=language,
            )

    return _cell_styles(monkeypatch, build, languages, {"PSCell"})


def test_payslip_cell_style_word_wrap_all_languages(monkeypatch):
    engine, factory = _factory()
    captured = _payslip_styles(monkeypatch, factory, ("ar", "en", "zh"))
    Base.metadata.drop_all(engine)
    engine.dispose()
    for language in ("ar", "en", "zh"):
        assert captured[language]["PSCell"].wordWrap is None


def test_payslip_name_wraps_at_word_boundaries(monkeypatch):
    from reportlab.platypus import Paragraph

    from app.reports import _pdf_cell

    engine, factory = _factory()
    captured = _payslip_styles(monkeypatch, factory, ("ar",))
    Base.metadata.drop_all(engine)
    engine.dispose()
    visual_tokens = set(_pdf_cell(LONG_NAME).split())
    paragraph = Paragraph(_pdf_cell(LONG_NAME), captured["ar"]["PSCell"])
    paragraph.wrap(70, 10000)  # narrow cell forces wrapping
    assert len(paragraph.blPara.lines) > 1
    for line in paragraph.blPara.lines:
        words = line[1] if isinstance(line, tuple) else line.words
        for word in words:
            for chunk in (word if isinstance(word, str) else getattr(word, "text", "")).split():
                assert chunk in visual_tokens


def test_hr_report_cell_style_word_wrap_all_languages(monkeypatch):
    from app.reports import build_hr_pdf

    engine, factory = _factory()

    def build(language):
        with factory() as db:
            build_hr_pdf(db, date(2026, 11, 1), date(2026, 11, 30), language=language)

    captured = _cell_styles(monkeypatch, build, ("ar", "en", "zh"), {"MYReportCell"})
    Base.metadata.drop_all(engine)
    engine.dispose()
    for language in ("ar", "en", "zh"):
        assert captured[language]["MYReportCell"].wordWrap is None
