"""The pay-basis preview page must not say a bonus is in the cash or overtime basis (basic only, Mo 29 Nov 2026 12:39:02 AM)."""
import re
from pathlib import Path
from app import i18n

ROOT = Path(__file__).resolve().parents[1]
AR = 'الكاش والإضافي يُحسبان على الراتب الأساسي فقط؛ مكافأة الأداء ومكافآت الحضور والإشغال والأخرى ومكافآت الموظفين غير داخلة في هذا الأساس.'
OLD = 'مكافأة الأداء تدخل أساس الكاش والإضافي فقط مع الأساسي'


def test_template_has_new_sentence_and_not_the_old_one():
    for name in ('pay_basis_preview.html', 'overtime_day_preview.html'):
        text = (ROOT / 'app' / 'templates' / name).read_text(encoding='utf-8')
        assert OLD not in text
    assert AR in (ROOT / 'app' / 'templates' / 'pay_basis_preview.html').read_text(encoding='utf-8')


def test_en_zh_are_pure_and_say_basic_only():
    en, zh = i18n.EN[AR], i18n.ZH[AR]
    assert 'basic salary only' in en and not re.search(r'[\u0600-\u06FF\u4e00-\u9fff]', en)
    assert '仅按基本工资' in zh and not re.search(r'[A-Za-z\u0600-\u06FF]', zh)
    assert OLD not in i18n.EN and OLD not in i18n.ZH
    label = 'مكافأة الأداء المحفوظة لهذا الشهر (للعرض فقط)'
    assert 'display only' in i18n.EN[label] and '仅供显示' in i18n.ZH[label]

def test_the_variance_comparison_guards_against_an_unknown_value():
    """`variance_hours > 0` on a None value is a template error and the page answered 500 (review D10, 16 Dec 2026).

    The comparison asks whether the figure is known before comparing it, so this renders the page's own template with
    the day's variance unknown: the fixed template renders, the old one raises (reviewer, 16 Dec 2026: a test that
    reads the template's text proves nothing)."""
    from types import SimpleNamespace

    from app.main import templates

    request = SimpleNamespace(state=SimpleNamespace(language='ar'), url=SimpleNamespace(path='/payroll'))
    from datetime import date
    from decimal import Decimal

    from app.pay_basis_preview import preview_pay_basis

    basis = preview_pay_basis(
        month_start=date(2026, 12, 1), basic_salary=Decimal(6000), performance_bonus=Decimal(0),
        attendance_bonus=Decimal(0), occupancy_bonus=Decimal(0), other_bonus=Decimal(0),
        staff_reward_amount=Decimal(0), cashout_days=Decimal(0), overtime_divisor_hours=8,
        manual_overtime_hours=Decimal(0))
    class _Unknown:
        """A stored policy the page was not given: it reads as absent, which is what an unset preview is."""

        def __getattr__(self, name):
            return _Unknown()

        def __bool__(self):
            return False

        def __str__(self):
            return ''

    payroll = SimpleNamespace(**{name: getattr(basis, name) for name in basis.__dataclass_fields__},
                              employee_name='موظف تجريبي', employee_code='SYN-1',
                              policy_preview=SimpleNamespace(month_start=date(2026, 12, 1), special_basis=Decimal('6000')),
                              item_id=1, run_id=1, current_run_status='draft', stored_salary_basis=Decimal('6000'))
    class _Day:
        """The day's figures: the hours asked for, no variance (the case that answered 500), and zeros elsewhere."""

        requested_hours = Decimal('2')
        variance_hours = None

        def __getattr__(self, name):
            return Decimal('0')

    result = SimpleNamespace(
        work_date='2026-12-16', evidence_issues=[], day_preview=_Day(),
        diagnostic_extra_hours=Decimal('0'), override_reason=None, attendance_snapshot=None,
        payroll=payroll,
    )
    html = templates.env.get_template('overtime_day_preview.html').render(
        request=request, admin='synthetic', csrf_token='synthetic', payroll=payroll, result=result,
        submitted={}, divisor=8)
    assert 'overtime-day-comparison' in html
