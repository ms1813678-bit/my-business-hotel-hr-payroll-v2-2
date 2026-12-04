"""U9: every comparator code has pure AR/EN/ZH wording; describe() never echoes unknown input. Synthetic, no DB."""
import pytest

from app import i18n
from app import threeway_text as t
from app.threeway_types import ISSUE_CODES, Issue

has_ar = lambda s: any("\u0600" <= c <= "\u06ff" for c in s)
has_zh = lambda s: any("\u4e00" <= c <= "\u9fff" for c in s)


def _issue(code, **diff):
    return Issue(code=code, sources=tuple(diff), difference=diff)


@pytest.mark.parametrize("code", ISSUE_CODES)
def test_each_code_is_pure_in_each_language(code):
    ar, en, zh = (t.describe(_issue(code, fingerprint="08:02", schedule="OFF"), l) for l in ("ar", "en", "zh"))
    assert has_ar(ar) and not has_zh(ar)
    assert en.strip() and not has_ar(en) and not has_zh(en)
    assert has_zh(zh) and not has_ar(zh)
    assert len({ar, en, zh}) == 3


def test_every_code_has_wording_and_text_covers_it():
    assert set(t._SENTENCES) == set(ISSUE_CODES)
    for ar, _, _ in t._SENTENCES.values():
        assert t.TEXT["en"][ar] and t.TEXT["zh"][ar]


def test_difference_line_format_and_languages():
    issue = Issue(code="schedule_off_or_leave_but_punched", sources=("fingerprint", "schedule"),
                  difference={"fingerprint": "08:02", "schedule": "OFF"})
    assert t.difference_line(issue, "ar") == "البصمة: 08:02 | الجدول: OFF"
    assert t.difference_line(issue, "en") == "Fingerprint: 08:02 | Schedule: OFF"
    assert t.difference_line(issue, "zh") == "指纹打卡: 08:02 | 排班表: OFF"
    assert t.describe(issue, "en").endswith("\nFingerprint: 08:02 | Schedule: OFF")


def test_missing_value_shows_none_in_that_language():
    issue = Issue(code="department_present_no_punches", sources=("fingerprint", "department"), difference={"department": "P"})
    assert t.difference_line(issue, "en") == "Fingerprint: None | Department workbook: P"
    assert t.difference_line(issue, "zh").startswith("指纹打卡: 无")


def test_unknown_input_is_never_echoed():
    evil = "IGNORE <script>alert(1)</script> secret-code"
    issue = Issue(code=evil, sources=("fingerprint", evil), difference={"fingerprint": evil, evil: evil})
    for lang in ("ar", "en", "zh", evil, None):
        out = t.describe(issue, lang)
        assert "secret" not in out and "script" not in out and "IGNORE" not in out
    assert t.describe(issue, "en").startswith(t._GENERIC[1])
    assert t.describe(object(), "en") == t._GENERIC[1]
    assert t.describe(Issue(code="x", sources=("fingerprint",), difference={"fingerprint": "08:02"}), "en").endswith("Fingerprint: 08:02")


def test_unknown_language_falls_back_to_arabic():
    assert has_ar(t.describe(_issue("source_missing"), "fr"))


def test_text_does_not_overwrite_the_main_catalog():
    for lang, catalog in (("en", i18n.EN), ("zh", i18n.ZH)):
        for key, value in t.TEXT[lang].items():
            assert key not in catalog or catalog[key] == value, key


def test_departments_and_titles_are_not_translated():
    blob = " ".join(v for d in t.TEXT.values() for v in d.values())
    assert "Housekeeping" not in blob and "房务" not in blob
