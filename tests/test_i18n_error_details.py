"""Error details that reached users in Arabic under EN/ZH (28 Nov review findings).

The HTTPException handler localizes ``detail`` through ``translate_text``
(app/main.py), so every detail string needs a catalog entry. These three were
missing: a temporary-password 403, the report-download 404, and the
restore-completed 409. The strings are read from the sources so a wording
change here fails loudly instead of passing on a stale copy.
"""
import re
from pathlib import Path

import pytest

from app.i18n import _translate_value

AR = re.compile(r'[\u0600-\u06FF]')
APP = Path(__file__).resolve().parent.parent / 'app'


def _source_detail(file_name, pattern):
    match = re.search(pattern, (APP / file_name).read_text(encoding='utf-8'))
    assert match, f'{file_name}: detail string not found; update this test with the new wording'
    return match.group(1)


DETAILS = {
    'temporary-password 403': ('dependencies.py', r'detail="([^"]*كلمة المرور المؤقتة[^"]*)"'),
    'report-download 404': ('main.py', r'detail="(الملف غير موجود\.)"'),
    'restore-completed 409': ('restore_lock.py', r'detail="(اكتمل استرجاع[^"]*)"'),
}


@pytest.mark.parametrize('name', sorted(DETAILS))
@pytest.mark.parametrize('language', ['en', 'zh'])
def test_error_detail_is_translated(name, language):
    file_name, pattern = DETAILS[name]
    detail = _source_detail(file_name, pattern)
    assert not AR.search(_translate_value(detail, language)), (name, language, detail)


@pytest.mark.parametrize('name', sorted(DETAILS))
def test_error_detail_stays_arabic_in_arabic(name):
    file_name, pattern = DETAILS[name]
    detail = _source_detail(file_name, pattern)
    assert _translate_value(detail, 'ar') == detail
