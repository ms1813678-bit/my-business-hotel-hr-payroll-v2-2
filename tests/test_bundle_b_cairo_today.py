"""Report and AI-query defaults use the Cairo calendar day and Cairo clock, not the server's."""
from datetime import date as real_date, datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.ai_hr_queries as aiq
import app.open_month as open_month
import app.report_builder as rb
import app.security_roster_compare as src
import app.weekly_summary as ws
from app.db import Base
from app.models import CAIRO_TZ


class ForbiddenServerDate(real_date):
    @classmethod
    def today(cls):
        raise AssertionError("the server date must not be used")


def _freeze(monkeypatch, *modules):
    # 30 Nov 22:30 UTC is 1 Dec 00:30 in Cairo (UTC+2 in winter).
    instant = datetime(2026, 11, 30, 22, 30, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                raise AssertionError("naive server clock must not be used")
            return instant.astimezone(tz)

    monkeypatch.setattr(open_month, "datetime", FrozenDateTime)
    for module in modules:
        monkeypatch.setattr(module, "date", ForbiddenServerDate)
        if hasattr(module, "datetime"):
            monkeypatch.setattr(module, "datetime", FrozenDateTime)


def test_ai_query_date_defaults_are_the_cairo_day(monkeypatch):
    _freeze(monkeypatch, aiq)
    assert aiq._parse_date("no date here") == real_date(2026, 12, 1)
    assert aiq._parse_month("no month here") == real_date(2026, 12, 1)


def test_security_roster_default_is_the_cairo_day(monkeypatch):
    _freeze(monkeypatch, src)
    assert src.parse_work_date_from_question("no date") == real_date(2026, 12, 1)


def test_report_period_default_uses_the_cairo_day(monkeypatch):
    _freeze(monkeypatch, rb)
    selection = rb.ReportSelection(period_choice="last_month")
    assert rb.resolve_period(selection) == (real_date(2026, 11, 1), real_date(2026, 11, 30))


def test_weekly_summary_default_end_is_the_cairo_day(monkeypatch):
    _freeze(monkeypatch, ws)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(ws, "SessionLocal", sessionmaker(bind=engine))
    assert ws.build_weekly_summary()["end"] == "2026-12-01"


def test_report_generated_at_is_the_cairo_clock(monkeypatch):
    _freeze(monkeypatch, rb)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for report_type in (rb.REPORT_TYPE_PAYROLL, rb.REPORT_TYPE_ATTENDANCE, rb.REPORT_TYPE_ADVANCES,
                            rb.REPORT_TYPE_LEAVE, rb.REPORT_TYPE_STAFF_ACTIONS):
            selection = rb.ReportSelection(report_type=report_type, period_choice="custom",
                                           start_date=real_date(2026, 11, 1), end_date=real_date(2026, 11, 30))
            result = rb.build_report(db, selection)
            assert result.generated_at.tzinfo is CAIRO_TZ, report_type
            if report_type != rb.REPORT_TYPE_STAFF_ACTIONS:  # that builder re-imports datetime locally, so the frozen clock misses it
                assert (result.generated_at.hour, result.generated_at.minute) == (0, 30), report_type


@pytest.mark.parametrize("question,expected", [
    ("attendance summary today", real_date(2026, 12, 1)),
    ("attendance summary yesterday", real_date(2026, 11, 30)),
    ("attendance summary tomorrow", real_date(2026, 12, 2)),
])
def test_attendance_today_yesterday_tomorrow_use_the_cairo_day(monkeypatch, question, expected):
    _freeze(monkeypatch, aiq)
    seen = []
    monkeypatch.setattr(aiq, "build_attendance_analysis", lambda **kw: seen.append(kw["work_date"]) or {})
    monkeypatch.setattr(aiq, "format_attendance_analysis", lambda report, language: "ok")
    assert aiq.answer_structured_hr_query(question) == "ok"
    assert seen == [expected]


def test_dates_that_disagree_with_the_chosen_period_are_refused_not_dropped():
    """A payroll report asked for December's dates with "this_month" answered November and said nothing.

    The screen sends the two dates with every request, so the rule is: dates equal to what the period resolves to are
    the same request and pass; dates that disagree are refused with the fix named (Main, 11 Dec 2026).
    """
    today = real_date(2026, 12, 11)
    # The good case first: no dates, and dates equal to the resolved period, both give November.
    plain = rb.ReportSelection(report_type=rb.REPORT_TYPE_PAYROLL, period_choice="this_month")
    assert rb.resolve_period(plain, today) == (real_date(2026, 11, 1), real_date(2026, 11, 30))
    same = rb.ReportSelection(report_type=rb.REPORT_TYPE_PAYROLL, period_choice="this_month",
                           start_date=real_date(2026, 11, 1), end_date=real_date(2026, 11, 30))
    assert rb.resolve_period(same, today) == (real_date(2026, 11, 1), real_date(2026, 11, 30))

    # December's dates beside "this_month" are refused, and the sentence names the way out.
    december = rb.ReportSelection(report_type=rb.REPORT_TYPE_PAYROLL, period_choice="this_month",
                               start_date=real_date(2026, 12, 1), end_date=real_date(2026, 12, 31))
    with pytest.raises(ValueError) as refused:
        rb.build_report(None, december, today=today)
    assert "فترة مخصصة" in str(refused.value), str(refused.value)

    # With the custom choice the same dates are the request, and they are used.
    custom = rb.ReportSelection(report_type=rb.REPORT_TYPE_PAYROLL, period_choice="custom",
                             start_date=real_date(2026, 12, 1), end_date=real_date(2026, 12, 31))
    assert rb.resolve_period(custom, today) == (real_date(2026, 12, 1), real_date(2026, 12, 31))
