"""Annual cash-out days are deducted from the termination cap; the clearance warning changes no number. Synthetic data."""
import re
from datetime import date
from fractions import Fraction
from types import SimpleNamespace

from app import leave_termination_decision as ltd


def _ev(released):
    row = SimpleNamespace(code='A', released_scenario_balance=released, earned_scenario_balance=released,
        ledger_total_separate=None, issues=())
    return SimpleNamespace(reconciliation=SimpleNamespace(rows=[row]), issues=(), evidence_sha256='0' * 64,
        under_six_months=False, annual_taken_since_hire=None)


def test_balance_10_cashed_out_5_cap_is_5_and_shown():
    info = ltd.info_from_evidence(_ev(Fraction(10)), 0, date(2026, 1, 1), cashout_days=Fraction(5))
    assert info['cap'] == 5 and info['through'] == 10 and info['texts']['cashout'] == ltd.display_days(Fraction(5))


def test_no_cashout_changes_nothing_and_cap_never_negative():
    assert ltd.info_from_evidence(_ev(Fraction(10)), 0, date(2026, 1, 1))['cap'] == 10
    assert ltd.info_from_evidence(_ev(Fraction(3)), 0, date(2026, 1, 1), cashout_days=Fraction(5))['cap'] == 0


def test_decide_all_cannot_exceed_remaining_after_cashout():
    info = ltd.info_from_evidence(_ev(Fraction(10)), 0, date(2026, 1, 1), cashout_days=Fraction(5))
    assert ltd.decide_days('all', '', info['cap']) == 5


class _Db:
    def __init__(self, rows):
        self.rows = rows
    def scalar(self, _q):
        return SimpleNamespace(id=1)
    def scalars(self, _q):
        return SimpleNamespace(all=lambda: self.rows)
    def get(self, *_args, **_kwargs):
        return None   # no opening group on record, so no opening basis date (H9)


def test_only_verified_receipts_count(monkeypatch):
    rows = [SimpleNamespace(id='a', days_canonical='5'), SimpleNamespace(id='b', days_canonical='2')]
    def fake(db, row):
        if row.id == 'b':
            raise ValueError('bad')
    monkeypatch.setattr(ltd, '_verify_cash_receipt', fake)
    assert ltd.verified_cashout_days(_Db(rows), 1) == 5


def test_clearance_warning_is_pure_in_each_language_and_not_a_payment_claim():
    from app.i18n import translate_text
    ar = re.search(r'تنبيه: شهر نهاية الخدمة[^<]*', open('app/templates/forms_clearance.html', encoding='utf-8').read()).group(0)
    for lang in ('en', 'zh'):
        out = translate_text(ar, lang)
        assert out != ar and not any('\u0600' <= c <= '\u06ff' for c in out)
    assert 'مسير رواتب' in ar and 'المخالصة' not in ar and 'دفع' not in ar


def test_warning_statuses_only_approved_and_closed():
    from app.clearance_prefill import SETTLED_RUN_STATUSES
    assert set(SETTLED_RUN_STATUSES) == {'approved', 'closed'}


def test_unverified_receipt_is_counted_as_warning_not_days(monkeypatch):
    rows = [SimpleNamespace(id='a', days_canonical='5'), SimpleNamespace(id='b', days_canonical='2')]
    def fake(db, row):
        if row.id == 'b':
            raise ValueError('bad')
    monkeypatch.setattr(ltd, '_verify_cash_receipt', fake)
    assert ltd.cashout_status(_Db(rows), 1) == (5, 1)
    info = ltd.info_from_evidence(_ev(Fraction(10)), 0, date(2026, 1, 1), cashout_days=Fraction(5), cashout_unverified=1)
    assert info['cap'] == 5 and info['cashout_unverified'] == 1
    html = open('app/templates/leave_termination_decision.html', encoding='utf-8').read()
    assert 'info.cashout_unverified' in html


def test_unverified_warning_is_pure_in_each_language():
    from app.i18n import translate_text
    ar = 'يوجد إيصال صرف نقدي للإجازة لم يتم التحقق منه ولم يُحتسب في الخصم. راجعه قبل اتخاذ القرار.'
    for lang in ('en', 'zh'):
        out = translate_text(ar, lang)
        assert out != ar and not any('\u0600' <= c <= '\u06ff' for c in out)


def test_decide_n_then_cash_out_m_makes_the_clearance_leave_line_stale(monkeypatch):
    from app import clearance_prefill as cp
    state = {'cashed': Fraction(0)}
    payload = {'selection_id': 1, 'days': '8'}
    monkeypatch.setattr(cp, 'last_service_end', lambda db, e: date(2026, 3, 15))
    monkeypatch.setattr(cp, 'latest_decision', lambda db, e, end: payload)
    monkeypatch.setattr(cp, 'employee_of_selection', lambda db, s: SimpleNamespace(id=7))
    monkeypatch.setattr(cp, 'clearance_leave_line', lambda p: None)
    monkeypatch.setattr(cp, 'leave_line_fresh', lambda line, p, digest: True)  # digest itself is unchanged
    monkeypatch.setattr(cp, 'through_date_information',
        lambda db, **kw: ltd.info_from_evidence(_ev(Fraction(10)), 0, date(2026, 3, 16), cashout_days=state['cashed']))
    assert cp.check_leave_fresh(None, 7, {}) is True      # decided 8 of 10
    state['cashed'] = Fraction(5)                          # 5 cashed out afterwards: cap is now 5 < 8
    assert cp.check_leave_fresh(None, 7, {}) is False
    state['cashed'] = Fraction(2)                          # cap 8 still covers the decided 8
    assert cp.check_leave_fresh(None, 7, {}) is True


def test_rehire_old_service_period_cashouts_do_not_reduce_the_new_cap(monkeypatch):
    rows = [SimpleNamespace(id='old', days_canonical='5', evaluated_on=date(2024, 5, 1)),
            SimpleNamespace(id='new', days_canonical='2', evaluated_on=date(2025, 6, 1))]
    monkeypatch.setattr(ltd, '_verify_cash_receipt', lambda db, row: None)
    bounds = {date(2025, 12, 31): (date(2025, 1, 1), None),
              date(2024, 6, 30): (date(2024, 1, 1), date(2025, 1, 1))}
    monkeypatch.setattr(ltd, 'service_period_bounds', lambda db, e, end: bounds[end])
    assert ltd.cashout_status(_Db(rows), 1, date(2025, 12, 31)) == (2, 0)   # new period: old 5 days ignored
    assert ltd.cashout_status(_Db(rows), 1, date(2024, 6, 30)) == (5, 0)    # old period: later 2 days ignored


class _PeriodDb:
    def __init__(self, periods):
        self.periods = periods
    def scalars(self, _q):
        return SimpleNamespace(all=lambda: self.periods)


def test_service_period_bounds_pick_the_period_ending_on_the_final_day():
    import pytest
    p1 = SimpleNamespace(start_date=date(2024, 1, 1), end_date=date(2024, 6, 30))
    p2 = SimpleNamespace(start_date=date(2025, 1, 1), end_date=date(2025, 12, 31))
    db = _PeriodDb([p1, p2])
    assert ltd.service_period_bounds(db, 1, date(2025, 12, 31)) == (date(2025, 1, 1), None)
    assert ltd.service_period_bounds(db, 1, date(2024, 6, 30)) == (date(2024, 1, 1), date(2025, 1, 1))
    with pytest.raises(ValueError):
        ltd.service_period_bounds(db, 1, date(2026, 1, 1))
