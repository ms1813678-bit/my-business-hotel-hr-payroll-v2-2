"""The department-file screen carries no Arabic on its English and Chinese pages.

Review finding (Main, 9 Dec 2026): nine text nodes in app/templates/leave_departments.html had no catalog entry, so they
stayed Arabic on the EN and ZH pages. Each node is pinned here. A whole-template sweep was tried and dropped: stripping the Jinja tags merges branches that
never render together, so it reports sentences that are already translated. The list is the reviewer's finding; a new
Arabic sentence on this page needs its own entry, and scripts/i18n_audit.py is the sweep that catches it.
"""
import html
import re

import pytest

from app.i18n import EN, ZH, translate_text

ARABIC = re.compile(r"[\u0600-\u06FF]")

NODES = [
    'تعذر تجهيز ملف القسم: مفيش سجل حضور من تاريخ الفتحة',
    '— سجّل الحضور أو غيّر تاريخ الفتحة.',
    'مفيش بصمة مسجلة يوم',
    'وملف القسم بيقول حاضر. لو الموظف حضر سجّله «حاضر — إدخال يدوي»، ولو سجّلته غياب هيتخصم منه يوم.',
    'خانة اليوم فاضية في ملف القسم، ومفيش بصمة مسجلة يوم',
    'حضور أقل من ٥ ساعات يوم',
    'محتاج قرار من الموارد البشرية يوم',
    'حاضر — إدخال يدوي',
    'غياب (خصم)',
]


@pytest.mark.parametrize("node", NODES)
def test_each_node_has_an_english_and_a_chinese_line_without_arabic(node):
    for catalog in (EN, ZH):
        line = catalog.get(node)
        assert line and not ARABIC.search(line), (node, line)
