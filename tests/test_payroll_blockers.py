"""A payroll refusal reaches the page with its own reason and its own facts, not a generic one."""
from pathlib import Path
from urllib.parse import parse_qs

from app.payroll_blockers import AbsenceDaysOverLimit, MidMonthHoursChange, PayrollBlocked


def test_midmonth_hours_carries_its_reason_and_the_facts_the_sentence_prints():
    exc = MidMonthHoursChange("blocked in the workflow", employee="سارة يوسف محمود", emp_code="MY-0001",
                              date="15/10/2026")
    query = parse_qs(exc.query())
    assert query["error"] == ["midmonth_hours"]
    assert query["employee"] == ["سارة يوسف محمود"]
    assert query["emp_code"] == ["MY-0001"]
    assert query["date"] == ["15/10/2026"]


def test_absence_over_limit_carries_the_month_limit():
    exc = AbsenceDaysOverLimit("blocked in the workflow", employee="محمد علي حسن", limit=31)
    query = parse_qs(exc.query())
    assert query["error"] == ["absence_over_limit"]
    assert query["employee"] == ["محمد علي حسن"]
    assert query["limit"] == ["31"]


def test_both_codes_have_a_branch_on_the_page_that_shows_them():
    templates = Path("app/templates")
    assert 'error == "midmonth_hours"' in (templates / "payroll.html").read_text(encoding="utf-8")
    assert 'error == "absence_over_limit"' in (templates / "payroll_run.html").read_text(encoding="utf-8")


def test_the_generic_reason_code_is_never_sent():
    assert PayrollBlocked().query() == "error=blocked"
