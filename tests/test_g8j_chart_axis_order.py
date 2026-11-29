"""Chart axis-order patch test (visual-acceptance fix list item 1): the six-month
monthly charts place the oldest month at the right for Arabic (RTL) and at the
left for English/Chinese (LTR). Asserted on the Drawing shape coordinates, not
on rendered pixels: the bar Rect x positions must decrease with month age in
RTL mode and increase in LTR mode.
"""
from app.report_builder import _monthly_chart_drawing, _monthly_chart_drawing_grouped

SERIES = [("06/2026", 10.0), ("07/2026", 20.0), ("08/2026", 30.0),
          ("09/2026", 40.0), ("10/2026", 50.0), ("11/2026", 60.0)]


def _bar_x_positions(drawing):
    from reportlab.graphics.shapes import Rect
    return [shape.x for shape in drawing.contents if isinstance(shape, Rect)]


def test_single_chart_rtl_oldest_month_at_right():
    xs = _bar_x_positions(_monthly_chart_drawing(SERIES, "#8a6d1a", ltr=False))
    assert xs == sorted(xs, reverse=True)  # index 0 (oldest) is rightmost


def test_single_chart_ltr_oldest_month_at_left():
    xs = _bar_x_positions(_monthly_chart_drawing(SERIES, "#8a6d1a", ltr=True))
    assert xs == sorted(xs)  # index 0 (oldest) is leftmost


def test_grouped_chart_axis_direction():
    rtl = _bar_x_positions(_monthly_chart_drawing_grouped(
        SERIES, SERIES, "#14495c", "#a33b32", "الحضور", "الغياب", ltr=False))
    ltr = _bar_x_positions(_monthly_chart_drawing_grouped(
        SERIES, SERIES, "#14495c", "#a33b32", "الحضور", "الغياب", ltr=True))
    # Two bars per month; per-month pair centers follow the axis direction.
    rtl_centers = [rtl[i] + rtl[i + 1] for i in range(0, len(rtl), 2)]
    ltr_centers = [ltr[i] + ltr[i + 1] for i in range(0, len(ltr), 2)]
    assert rtl_centers == sorted(rtl_centers, reverse=True)
    assert ltr_centers == sorted(ltr_centers)


def test_grouped_chart_keeps_series_pairing():
    """Direction flip must not swap which bar carries which series within a month."""
    drawing = _monthly_chart_drawing_grouped(
        SERIES, SERIES, "#14495c", "#a33b32", "الحضور", "الغياب", ltr=True)
    from reportlab.graphics.shapes import Rect
    rects = [shape for shape in drawing.contents if isinstance(shape, Rect)]
    first_month = rects[0:2]
    assert first_month[0].x < first_month[1].x  # series A still left of series B


def test_monthly_pdf_wires_ltr_from_language(monkeypatch):
    """build_monthly_pdf must pass ltr = (language != 'ar') to both chart builders;
    a call-site mutant that drops or hardcodes the flag fails here."""
    from datetime import date

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import app.report_builder as rb
    from app.db import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    calls = []
    monkeypatch.setattr(
        rb, "_monthly_chart_drawing",
        lambda series, color, ltr=False: calls.append(("single", ltr)) or _monthly_chart_drawing(series, color, ltr=ltr),
    )
    monkeypatch.setattr(
        rb, "_monthly_chart_drawing_grouped",
        lambda a, b, ca, cb, la, lb, ltr=False: calls.append(("grouped", ltr)) or _monthly_chart_drawing_grouped(a, b, ca, cb, la, lb, ltr=ltr),
    )
    try:
        with factory() as db:
            for language in ("ar", "en", "zh"):
                rb.build_monthly_pdf(db, date(2026, 11, 1), {8, 9}, language=language)
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    assert calls == [
        ("single", False), ("grouped", False),
        ("single", True), ("grouped", True),
        ("single", True), ("grouped", True),
    ]
