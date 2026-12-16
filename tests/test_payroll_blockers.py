"""A payroll refusal reaches the page with its own reason and its own facts, not a generic one."""
from pathlib import Path
from urllib.parse import parse_qs

from app.payroll_blockers import (AbsenceDaysOverLimit, AbsenceNotWholeDays, MidMonthHoursChange, PayrollBlocked,
                                  refusal_message)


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


def test_absence_not_whole_carries_the_figure_that_was_typed():
    exc = AbsenceNotWholeDays("blocked in the workflow", employee="محمد علي حسن", entered="1.5")
    query = parse_qs(exc.query())
    assert query["error"] == ["absence_not_whole"]
    assert query["employee"] == ["محمد علي حسن"]
    assert query["entered"] == ["1.5"]


def test_the_run_page_has_a_branch_for_the_two_absence_refusals():
    """The payroll page no longer lists codes: it prints the sentence the code carries. The run page still branches, so
    the branch is what is pinned here, and the payroll page's own behaviour is proven by rendering it
    (tests/test_payroll_routes.py::test_the_payroll_page_prints_a_midmonth_hours_refusal_in_the_page_language)."""
    templates = Path("app/templates")
    assert 'error == "absence_over_limit"' in (templates / "payroll_run.html").read_text(encoding="utf-8")
    assert 'error == "absence_not_whole"' in (templates / "payroll_run.html").read_text(encoding="utf-8")


def test_every_refusal_code_prints_its_own_sentence_in_all_three_languages():
    for code, params in (("midmonth_hours", {"employee": "A", "emp_code": "E1", "date": "15/10/2026"}),
                         ("absence_over_limit", {"employee": "A", "limit": "30"}),
                         ("absence_not_whole", {"employee": "A", "entered": "1.5"})):
        for language in ("ar", "en", "zh"):
            assert refusal_message(code, params, language), (code, language)


def test_the_generic_reason_code_is_never_sent():
    assert PayrollBlocked().query() == "error=blocked"


def test_the_page_sentence_names_the_employee_in_the_page_language():
    """A payroll page speaks one language (11 Dec 2026): the Arabic name belongs to the Arabic sentence only."""
    params = {"employee": "مروة محمد", "emp_code": "MY-0001", "date": "15/10/2026"}
    for language in ("en", "zh"):
        message = refusal_message("midmonth_hours", params, language)
        assert "Marwa Mohamed" in message, (language, message)
        assert not any("\u0600" <= c <= "\u06ff" for c in message), (language, message)
    assert "مروة محمد" in refusal_message("midmonth_hours", params, "ar")


def test_a_blocker_never_stops_even_when_the_name_has_nothing_to_spell():
    """A refusal that cannot name the employee is worse than a mixed script, so the stored name prints as it is.

    The point is not that a sentence arrives - it is that the name is still inside it. Asserting only "not empty"
    passes when the spelling drops the name altogether, which is what swapping ui_person_name for spelled_name does.
    """
    for stored in ("—", "12345"):
        for language in ("ar", "en", "zh"):
            message = refusal_message("absence_not_whole", {"employee": stored, "entered": "1.5"}, language)
            assert message.strip(), (stored, language)
            assert stored in message, (stored, language, message)
    # A stored name that is empty prints nothing there, and the sentence still arrives: this is the only case where
    # there is no name to look for.
    for language in ("ar", "en", "zh"):
        message = refusal_message("absence_not_whole", {"employee": "", "entered": "1.5"}, language)
        assert message.strip() and "1.5" in message, (language, message)


def test_every_refusal_prints_the_facts_its_own_sentence_carries():
    """Each code is measured on its own facts, not on "a sentence arrived": a dropped figure is a wrong message."""
    cases = {
        "midmonth_hours": {"employee": "مروة محمد", "emp_code": "MY-0001", "date": "15/10/2026"},
        "absence_over_limit": {"employee": "مروة محمد", "limit": "31"},
        "absence_not_whole": {"employee": "مروة محمد", "entered": "1.5"},
    }
    for code, params in cases.items():
        for language in ("ar", "en", "zh"):
            message = refusal_message(code, params, language)
            for key in ("emp_code", "date", "limit", "entered"):
                if key in params:
                    assert params[key] in message, (code, language, key, message)


def test_a_limit_of_zero_is_written_as_zero_not_as_nothing():
    """`params.get(key) or ""` turned a limit of zero into an empty string, so the sentence said "the limit is" and
    stopped (16 Dec 2026)."""
    from app.payroll_blockers import refusal_message

    # The code is named, not taken from whatever the table happens to hold first: the first code carries no {limit},
    # so the assertion passed or failed on dictionary order rather than on the zero (16 Dec 2026).
    message = refusal_message('absence_over_limit', {'limit': 0, 'employee': 'X'}, 'ar')
    assert '0' in message, message
