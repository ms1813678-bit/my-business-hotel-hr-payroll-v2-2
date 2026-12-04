"""Arabic vocabulary change (Mo, 30 Nov 2026): سنين -> سنوات, شريحة -> فئة (leave tier),
التسوية -> المخالصة only where it means the end-of-service settlement.
Value corrections and the annual leave settlement keep تسوية. EN and ZH dict keys follow the Arabic text."""
import re
from pathlib import Path

from app.i18n import EN, ZH

ROOT = Path(__file__).resolve().parents[1]
OLD = ['سنين', 'السنين', 'شريحة', 'الشريحة', 'شرائح', 'الشرائح', 'التسوية مفتوحة', 'التسوية النهائية',
       'عند تسوية إنهاء الخدمة', 'القرار عند التسوية']
NEW_KEYS = ['سنوات التأمينات', 'المخالصة مفتوحة: على الموظف دين. لا تُطبع ورقة إخلاء الطرف النهائية حتى تحديد طريقة السداد.',
            'المخالصة النهائية للموظفين المذكورين مفتوحة حتى سداد المديونية كاملة.',
            'أؤكد أن هذا قراري عند مخالصة إنهاء الخدمة', 'فئة السنوي بأدلة ناقصة']


def _ui_files():
    for sub in ('app',):
        for p in (ROOT / sub).rglob('*'):
            if p.suffix in ('.py', '.html', '.js') and '__pycache__' not in p.parts:
                yield p


def test_old_words_are_gone_from_ui_text():
    hits = []
    for p in _ui_files():
        text = p.read_text(encoding='utf-8')
        hits += [f'{p.relative_to(ROOT)}: {w}' for w in OLD if w in text]
    assert not hits, hits


def test_new_arabic_keys_exist_in_english_and_chinese():
    for k in NEW_KEYS:
        assert k in EN and k in ZH, k
    assert not [k for k in list(EN) + list(ZH) if any(w in k for w in OLD)]


def test_other_meanings_of_tasweya_are_kept():
    text = (ROOT / 'app' / 'templates' / 'leave_annual_settlement.html').read_text(encoding='utf-8')
    # Mo 4 Dec 2026 22:05 (through Main): the year-end settlement reads المخالصة السنوية; تسوية stays for balance adjustments.
    assert 'المخالصة السنوية' in text and 'التسوية السنوية' not in text
    assert 'تسوية حضور' in (ROOT / 'app' / 'staff_actions_workflow.py').read_text(encoding='utf-8')
