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
