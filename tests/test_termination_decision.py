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


def test_amount_is_basic_only_over_30_bonus_ignored():
    item = SimpleNamespace(salary_basis=Decimal('3000.00'), performance_bonus=Decimal('600.00'))
    assert information_amount(Fraction(5), item).cash_egp == Decimal('500.00')   # 5 x 3000 / 30, the 600 bonus ignored
    assert information_amount(Fraction(1, 2), item).cash_egp == Decimal('50.00')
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
        evidence_sha256='0' * 64, under_six_months=False, annual_taken_since_hire=None)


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


def test_short_service_cancels_entitlement_and_deducts_taken_days():
    from datetime import date
    from app.leave_termination_decision import deduction_amount, info_from_evidence
    ev = _stub_evidence(Fraction(9), Fraction(9), Fraction(9))
    ev.under_six_months = True
    ev.annual_taken_since_hire = 4
    info = info_from_evidence(ev, 0, date(2026, 1, 1))
    assert info['cap'] == 0 and info['entitlement_cancelled'] is True
    assert info['deduction_days'] == 4 and info['through'] == 9   # info rows keep the projection
    item = SimpleNamespace(salary_basis=Decimal('3000.00'), performance_bonus=Decimal('600.00'))
    assert deduction_amount(info, item).cash_egp == Decimal('400.00')   # 4 x 3000 / 30, basic only
    # bonuses never enter the valuation: a bigger approved performance bonus changes nothing
    richer = SimpleNamespace(salary_basis=Decimal('3000.00'), performance_bonus=Decimal('9999.00'))
    assert deduction_amount(info, richer).cash_egp == Decimal('400.00')
    assert deduction_amount(info, None) is None
    # unknown taken days: no amount, never zero
    ev.annual_taken_since_hire = None
    unknown = info_from_evidence(ev, 0, date(2026, 1, 1))
    assert unknown['deduction_days'] is None and deduction_amount(unknown, item) is None
    # zero taken: nothing to deduct
    ev.annual_taken_since_hire = 0
    assert deduction_amount(info_from_evidence(ev, 0, date(2026, 1, 1)), item) is None


def test_six_months_or_more_and_unknown_do_not_cancel_or_deduct():
    from datetime import date
    from app.leave_termination_decision import deduction_amount, info_from_evidence
    item = SimpleNamespace(salary_basis=Decimal('3000.00'), performance_bonus=Decimal('600.00'))
    for flag in (False, None):
        ev = _stub_evidence(Fraction(4), Fraction(4), Fraction(4))
        ev.under_six_months = flag
        ev.annual_taken_since_hire = 3
        info = info_from_evidence(ev, 0, date(2026, 1, 1))
        assert info['entitlement_cancelled'] is False and info['deduction_days'] is None
        assert info['cap'] == 4 and deduction_amount(info, item) is None


def test_recorded_valuation_texts_are_the_ones_clearance_dues_accepts():
    import app.leave_termination_decision as module
    from app.clearance_dues import KNOWN_DEDUCTION_VALUATIONS, KNOWN_INFORMATION_VALUATIONS
    assert module.DEDUCTION_VALUATION in KNOWN_DEDUCTION_VALUATIONS
    assert module.INFORMATION_VALUATION in KNOWN_INFORMATION_VALUATIONS


def test_short_service_with_other_blockers_keeps_cap_zero_and_an_honest_amount():
    from datetime import date
    from app.leave_termination_decision import deduction_amount, info_from_evidence
    item = SimpleNamespace(salary_basis=Decimal('3000.00'), performance_bonus=Decimal('0.00'))
    ev = _stub_evidence(Fraction(9), Fraction(9), Fraction(9), issues=['multiple_service_periods_rehire_scope_unresolved',
        'annual_use_history_incomplete_not_zero'])
    ev.under_six_months = True
    ev.annual_taken_since_hire = None      # unknown history is never zero
    info = info_from_evidence(ev, 0, date(2026, 1, 1))
    assert info['cap'] == 0 and info['blockers'] and info['deduction_days'] is None
    assert deduction_amount(info, item) is None
    ev.annual_taken_since_hire = 2         # known days with a blocker: still shown, cap still zero
    info = info_from_evidence(ev, 0, date(2026, 1, 1))
    assert info['cap'] == 0 and deduction_amount(info, item).cash_egp == Decimal('200.00')


def test_deduction_is_rounded_once_and_never_negative_or_fractional_input_free():
    from datetime import date
    from app.leave_termination_decision import deduction_amount, info_from_evidence
    ev = _stub_evidence(Fraction(0), Fraction(0), None)
    ev.under_six_months = True
    ev.annual_taken_since_hire = 1
    item = SimpleNamespace(salary_basis=Decimal('1000.00'), performance_bonus=Decimal('1.00'))
    amount = deduction_amount(info_from_evidence(ev, 0, date(2026, 1, 1)), item).cash_egp
    assert amount == Decimal('33.33') and amount > 0     # 1000 / 30 rounded once, bonus 1.00 not counted


def test_active_employee_uses_the_same_inclusive_count():
    from datetime import date
    from app.leave_termination_evidence import is_under_six_months
    hire = date(2026, 1, 1)
    assert is_under_six_months(hire, date(2026, 6, 29)) is True
    assert is_under_six_months(hire, date(2026, 6, 30)) is False


def test_a_posted_carry_expiry_is_subtracted_from_the_cap():
    """H10: days a posted expiry removed are not payable at termination."""
    from datetime import date
    from app.leave_termination_decision import info_from_evidence
    evidence = _stub_evidence(Fraction(9), Fraction(12), Fraction(9))
    assert info_from_evidence(evidence, 0, date(2026, 1, 1))['cap'] == 9
    assert info_from_evidence(evidence, 0, date(2026, 1, 1), expired_days=Fraction(3))['cap'] == 6
    assert info_from_evidence(evidence, 0, date(2026, 1, 1), cashout_days=Fraction(4),
                              expired_days=Fraction(8))['cap'] == 0


def test_an_older_period_expiry_does_not_eat_the_new_periods_cap(monkeypatch):
    """H10: expired_days is bounded by the service period, as cashout_status is, so a rehire starts clean."""
    from datetime import date
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app import leave_carry_expiry
    from app.db import Base
    from app.leave_termination_decision import expired_days
    from app.models import (Department, Employee, EmployeeServicePeriod, LeaveBalanceTransaction,
                            LeaveCarryExpiry, LeaveType)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    monkeypatch.setattr(leave_carry_expiry, "verify_expiry_receipt", lambda db, row: row)
    department = Department(name="D", name_en="D", name_zh="D", active=True)
    db.add(department)
    db.flush()
    annual = LeaveType(code="annual", name_ar="سنوي", name_en="Annual", active=True, tracks_balance=True)
    db.add(annual)
    db.flush()
    employee = Employee(code="REHIRE", full_name="REHIRE", department_id=department.id, position="P",
                        hire_date=date(2025, 1, 1), status="active",
                        basic_salary=Decimal("3000"), daily_hours=Decimal("8"))
    db.add(employee)
    db.flush()
    db.add_all([
        EmployeeServicePeriod(employee_id=employee.id, start_date=date(2025, 1, 1),
                              end_date=date(2025, 12, 31), start_reason="hire"),
        EmployeeServicePeriod(employee_id=employee.id, start_date=date(2026, 3, 1),
                              end_date=date(2026, 9, 30), start_reason="rehire"),
    ])
    for index, (released_on, days) in enumerate([(date(2025, 12, 15), 4), (date(2026, 5, 1), 3)]):
        ledger = LeaveBalanceTransaction(
            employee_id=employee.id, leave_type_id=annual.id, transaction_type="adjustment",
            days_delta=-days, reason="Synthetic expiry", created_by="synthetic",
            source_operation_key=("a" if index == 0 else "b") * 64, source_digest=("c" if index == 0 else "d") * 64,
            earning_year=released_on.year, released_on=released_on)
        db.add(ledger)
        db.flush()
        db.add(LeaveCarryExpiry(id=f"expiry-{index}", employee_id=employee.id, leave_type_id=annual.id,
                                grant_kind="carry",
                                grant_id=f"grant-{index}", ledger_id=ledger.id,
                                excluded_canonical=str(Fraction(days)),
                                source_digest="e" * 64, request_json="{}", request_digest="f" * 64,
                                result_json="{}", result_digest="1" * 64))
    db.flush()
    assert expired_days(db, employee.id) == Fraction(7)                          # both periods, unbounded
    assert expired_days(db, employee.id, date(2026, 9, 30)) == Fraction(3)       # the new period only
    assert expired_days(db, employee.id, date(2025, 12, 31)) == Fraction(4)      # the old period only
    db.close()
    engine.dispose()
