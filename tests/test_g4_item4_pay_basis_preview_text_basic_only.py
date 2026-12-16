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

    The comparison now asks whether the figure is known before comparing it. (A full render of this page needs the
    payroll context the route builds; the leave explanation's own page test covers the same shape end to end.)
    """
    text = (ROOT / 'app' / 'templates' / 'overtime_day_preview.html').read_text(encoding='utf-8')
    assert 'result.day_preview.variance_hours is not none and result.day_preview.variance_hours > 0' in text
    assert '{% elif result.day_preview.variance_hours > 0 %}' not in text, 'the bare comparison is back'
