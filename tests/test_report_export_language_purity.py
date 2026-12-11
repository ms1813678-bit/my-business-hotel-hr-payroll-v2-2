"""The export says what the screen says, in the page's language - including the payroll run's state.

The Payroll sheet printed «Allowances» in the Arabic and Chinese exports, the only English header among 27 translated
ones, and it printed the stored run status (`closed`, `approved`, `draft`) raw while the screen shows a word
(Claude/ChatGPT print review, 11 Dec 2026).
"""
import pytest

from app.reports import _legacy_enum, _legacy_L


def test_the_allowances_header_is_translated():
    assert _legacy_L("Allowances", "ar") == "البدلات"
    assert _legacy_L("Allowances", "zh") == "津贴"
    assert _legacy_L("Allowances", "en") == "Allowances"


@pytest.mark.parametrize("code,ar,en,zh", [
    ("closed", "مغلق", "Closed", "已关闭"),
    ("approved", "معتمد", "Approved", "已批准"),
    ("draft", "مسودة", "Draft", "草稿"),
    ("reopened", "معاد فتحه", "Reopened", "已重新打开"),
])
def test_the_run_status_prints_a_word_not_the_stored_code(code, ar, en, zh):
    assert (_legacy_enum(code, "ar"), _legacy_enum(code, "en"), _legacy_enum(code, "zh")) == (ar, en, zh)


def test_an_unknown_code_is_left_alone_rather_than_guessed():
    assert _legacy_enum("synthetic_unknown_state", "ar") == "synthetic_unknown_state"


def test_the_status_column_is_found_after_the_headers_are_translated():
    """The Arabic and Chinese files carry the translated header, so the code column must be found before that.

    The pass that translates a stored status looked the header up by its English name *after* translating the header,
    found nothing, and the Payroll sheet printed `closed` beside 27 translated headers (11 Dec 2026). This reads the
    source order, because the columns are chosen in the same loop that translates them.
    """
    import inspect

    from app import reports

    source = inspect.getsource(reports.build_hr_workbook)
    pick = source.index('enum_columns = {')
    translate = source.index('header_cell.value = _legacy_L(header_cell.value, language)')
    assert pick < translate, 'the code columns must be picked from the authored headers, before translation'
