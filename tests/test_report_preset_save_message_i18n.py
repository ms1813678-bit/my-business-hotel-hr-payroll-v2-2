"""The report preset save error must not stay Arabic in the English and Chinese views."""
import re

from app.i18n import translate_text

ARABIC = re.compile(r"[\u0600-\u06ff]")
MESSAGE = "تعذر حفظ الاختيار الآن، حاول مرة أخرى."


def test_report_preset_save_message_is_translated():
    # The message report_builder raises when a preset cannot be saved.
    source = open("app/report_builder.py", encoding="utf-8").read()
    assert 'raise ValueError("%s")' % MESSAGE in source
    english = translate_text(MESSAGE, "en")
    chinese = translate_text(MESSAGE, "zh")
    assert english == "Could not save the selection right now. Please try again."
    assert chinese == "暂时无法保存方案，请重试。"
    assert not ARABIC.search(english) and not ARABIC.search(chinese)
    # Arabic keeps its own sentence untouched.
    assert translate_text(MESSAGE, "ar") == MESSAGE
