"""The two partial-day alerts (Mo, 29 Nov 2026 9:12:43) are shown in pure Arabic, English and Chinese."""
import re

import pytest

from app.main import _attendance_notes_display

CASES = {
    "odd_fingerprint_punch_count": ("عدد البصمات فردي؛ قد تكون بصمة ناقصة", "Odd number of punches; one may be missing", "打卡次数为奇数，可能漏打一次"),
    "short_day_over_two_hours": ("اليوم أقصر من الوردية بأكثر من ساعتين", "Day is more than 2 hours shorter than the shift", "当天时长比班次短超过2小时"),
}


@pytest.mark.parametrize("token", sorted(CASES))
def test_each_alert_has_an_exact_label_in_each_language_and_no_raw_token(token):
    ar, en, zh = CASES[token]
    assert _attendance_notes_display(token, "ar") == ar
    assert _attendance_notes_display(token, "en") == en
    assert _attendance_notes_display(token, "zh") == zh
    assert not re.search(r"[\u4e00-\u9fff]", en) and not re.search(r"[A-Za-z]{4,}", zh.replace("2", ""))
