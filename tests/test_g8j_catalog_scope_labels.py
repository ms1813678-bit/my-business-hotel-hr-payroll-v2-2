"""Catalog + scope-line patch tests (visual-acceptance fix list items 2, 4, 5):
- item 4: the 'N موظف' scope line pluralizes in English only;
- item 2: the 'السلف المخصومة' column header is short enough not to wrap mid-word;
- item 5: 'البيان'/'حالة الموظف الحالية' wording and a single 'Cancelled' spelling.
These assert the runtime winning values of the translation dicts (last update wins),
so a later duplicate key that reintroduces the old wording also fails here.
"""
from app.i18n import EN, ZH
from app.report_builder import _employee_count_label, _L


def _L_for(language):
    return lambda text: _L(text, language)


def test_scope_line_employee_count_pluralizes_in_english_only():
    assert _employee_count_label(1, _L_for("en"), "en") == "1 Employee"
    assert _employee_count_label(2, _L_for("en"), "en") == "2 Employees"
    assert _employee_count_label(3, _L_for("ar"), "ar") == "3 موظف"
    assert _employee_count_label(4, _L_for("zh"), "zh") == "4 名员工"


def test_advances_deducted_header_is_short():
    assert EN["السلف المخصومة"] == "Advances"
    assert ZH["السلف المخصومة"]  # unchanged, presence only


def test_details_and_current_status_wording():
    assert EN["البيان"] == "Details"
    assert ZH["البيان"] == "详情"
    assert EN["حالة الموظف الحالية"] == "Current status"


def test_cancelled_spelling_is_consistent():
    assert EN["ملغاة"] == "Cancelled"
    assert EN["ملغي"] == "Cancelled"
