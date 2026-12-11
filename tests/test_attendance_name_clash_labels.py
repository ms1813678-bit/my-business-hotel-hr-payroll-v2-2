"""The name-clash notice and the narrowed refusal text are shown in pure English and Chinese (Mo, 29 Nov 2026 9:13:53)."""
import re

import pytest

from app.i18n import EN, ZH

LINES = ["أسماء تطابق أكثر من موظف، لذلك لم تُطابَق البصمات المعرَّفة بالاسم فقط:",
         "رقم البصمة أو الكود مسجّل لأكثر من موظف. صحّح بيانات أحدهما ثم ارفع الملف من جديد."]


@pytest.mark.parametrize("line", LINES)
def test_each_line_has_a_pure_english_and_a_pure_chinese_translation(line):
    assert re.search(r"[A-Za-z]", EN[line]) and not re.search(r"[\u0600-\u06FF\u4e00-\u9fff]", EN[line])
    assert re.search(r"[\u4e00-\u9fff]", ZH[line]) and not re.search(r"[\u0600-\u06FF]", ZH[line])


def test_the_new_error_text_is_the_one_the_route_shows():
    """The screen reads the reason table, so the sentence the route shows is the sentence that was translated."""
    from app.attendance_reasons import attendance_reason
    assert attendance_reason(ValueError('ambiguous_employees'), 'ar') == LINES[1]
