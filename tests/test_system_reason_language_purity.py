"""A stored workflow reason must print in the page's own language.

The balance history printed `Manual HR opening: أرصدة افتتاحية` on the Arabic page: a constant English prefix glued to
an Arabic note. The stored string is what the apply path writes and what the receipt covers, so the line is produced at
render time instead: the prefix localizes, the note the HR user typed stays exactly as typed.
"""
from app.audit_display import system_reason
from app.leave_opening_apply import OPENING_REASON_PREFIX

NOTE = 'رصيد منقول من ملف 2025'


def test_manual_hr_opening_prefix_localizes_and_the_typed_note_survives():
    stored = OPENING_REASON_PREFIX + NOTE
    arabic = system_reason(stored, 'ar')
    english = system_reason(stored, 'en')
    chinese = system_reason(stored, 'zh')
    assert arabic == 'أرصدة افتتاحية يدوية: ' + NOTE
    assert english == 'Manual HR opening: ' + NOTE
    assert chinese == '手工录入的期初余额：' + NOTE


def test_no_page_prints_the_english_prefix_inside_an_arabic_or_chinese_line():
    stored = OPENING_REASON_PREFIX + NOTE
    for language in ('ar', 'zh'):
        rendered = system_reason(stored, language)
        assert 'Manual HR opening' not in rendered, (language, rendered)
        assert rendered.endswith(NOTE), (language, rendered)


def test_the_stored_prefix_is_the_one_the_render_knows():
    # Fails the moment the apply path writes a different prefix than the render localizes: the screen would then show
    # the raw stored string again.
    assert system_reason(OPENING_REASON_PREFIX + NOTE, 'ar').startswith('أرصدة افتتاحية يدوية: ')
