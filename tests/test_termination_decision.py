"""Termination annual-leave decision: exact cap, information-only amount, no posting."""
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace

import pytest

from app.leave_termination_decision import decide_days, information_amount


def test_none_is_zero_all_is_remaining_and_days_are_exact():
    assert decide_days('none', '', Fraction(9)) == 0
    assert decide_days('all', '', Fraction(15, 2)) == Fraction(15, 2)
    assert decide_days('days', '2.5', Fraction(9)) == Fraction(5, 2)
    assert decide_days('days', '7/3', Fraction(7, 3)) == Fraction(7, 3)


def test_days_above_the_balance_or_non_positive_are_refused():
    for bad in ('9.01', '0', '-1', '', 'abc', '1/0'):
        with pytest.raises(ValueError):
            decide_days('days', bad, Fraction(9))
    with pytest.raises(ValueError):
        decide_days('weekly', '', Fraction(9))


def test_negative_balance_means_zero_days():
    assert decide_days('all', '', Fraction(-3)) == 0
    assert decide_days('none', '', Fraction(-3)) == 0
    with pytest.raises(ValueError):
        decide_days('days', '1', Fraction(-3))


def test_amount_reuses_the_cash_rule_basic_plus_performance_over_30():
    item = SimpleNamespace(salary_basis=Decimal('3000.00'), performance_bonus=Decimal('600.00'))
    assert information_amount(Fraction(5), item).cash_egp == Decimal('600.00')
    assert information_amount(Fraction(1, 2), item).cash_egp == Decimal('60.00')
    assert information_amount(Fraction(0), item) is None
    assert information_amount(Fraction(5), None) is None


def test_same_code_snapshot_but_other_employee_id_is_refused():
    from app.leave_termination_decision import basis_for
    item = SimpleNamespace(employee_id=22, employee_code_snapshot='SYN-SAME',
        salary_basis=Decimal('3000'), performance_bonus=Decimal('600'))
    db = SimpleNamespace(get=lambda *a, **k: item)
    with pytest.raises(ValueError):
        basis_for(db, SimpleNamespace(id=11, code='SYN-SAME'), 1)


def test_cap_is_the_released_balance_never_earned_or_ledger():
    from app.leave_termination_decision import cap_of
    # earned 10, released 4, ledger 7: only the released scenario sets the cap.
    assert cap_of(Fraction(4), False) == 4
    assert cap_of(Fraction(-2), False) == 0
    assert cap_of(Fraction(9, 2), False) == Fraction(9, 2)
    assert cap_of(Fraction(4), True) == 0          # any evidence gap forces zero


def test_blocking_issue_tables_cover_the_required_gaps():
    from app.leave_termination_decision import BLOCKING_ISSUES, BLOCKING_ROW_ISSUES
    assert 'six_month_boundary_incomplete_dates' in BLOCKING_ISSUES
    assert {'category_inactive', 'category_not_balance_tracked',
            'exact_ledger_category_unresolved'} <= set(BLOCKING_ROW_ISSUES)
    # always-present row issues are information only (writer default)
    assert 'ledger_overlap_not_reconciled' not in BLOCKING_ROW_ISSUES
    assert 'selected_opening_is_not_released_credit' not in BLOCKING_ROW_ISSUES


def test_payroll_run_statuses_are_localized_in_all_languages():
    from app.audit_display import STATUS_LABELS_AR
    from app.i18n import translate_text
    for status in ('draft', 'approved', 'closed', 'reopened'):
        label = STATUS_LABELS_AR[status]
        for lang in ('en', 'zh'):
            out = translate_text(label, lang)
            assert out != label and not any('\u0600' <= c <= '\u06ff' for c in out), (status, lang)


def _stub_evidence(released, earned, ledger, row_issues=(), issues=()):
    row = SimpleNamespace(code='A', released_scenario_balance=released, earned_scenario_balance=earned,
        ledger_total_separate=ledger, issues=tuple(row_issues))
    return SimpleNamespace(reconciliation=SimpleNamespace(rows=[row]), issues=tuple(issues),
        evidence_sha256='0' * 64)


def test_cap_follows_released_when_earned_released_and_ledger_all_differ():
    from datetime import date
    from app.leave_termination_decision import info_from_evidence
    info = info_from_evidence(_stub_evidence(Fraction(4), Fraction(10), Fraction(7)), 0, date(2026, 1, 1))
    assert (info['cap'], info['through'], info['earned'], info['ledger']) == (4, 4, 10, 7)
    assert info['release_on'] == '2026-01-01'
    # released above earned and above ledger: still released
    assert info_from_evidence(_stub_evidence(Fraction(9), Fraction(2), Fraction(1)), 0, date(2026, 1, 1))['cap'] == 9
    # blocking issues from either source force zero
    assert info_from_evidence(_stub_evidence(Fraction(4), Fraction(10), Fraction(7),
        issues=['six_month_boundary_incomplete_dates']), 0, date(2026, 1, 1))['cap'] == 0
    assert info_from_evidence(_stub_evidence(Fraction(4), Fraction(10), Fraction(7),
        row_issues=['category_inactive']), 0, date(2026, 1, 1))['cap'] == 0
    # information-only row issues do not block
    assert info_from_evidence(_stub_evidence(Fraction(4), Fraction(10), Fraction(7),
        row_issues=['selected_opening_is_not_released_credit', 'ledger_overlap_not_reconciled',
                    'full_calendar_month_not_finished']), 0, date(2026, 1, 1))['cap'] == 4


def test_release_offset_is_one_switch():
    import app.leave_termination_decision as module
    assert module.RELEASE_DAYS_AFTER_END in (0, 1)  # writer default 1 pending Mo's answer
