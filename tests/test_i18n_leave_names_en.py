"""Every Chinese catalog key has an English translation, and English values carry no Arabic
script. Pins the 14 leave-type names that existed only in ZH (reviewer finding, 29 Nov 2026):
without them the English UI showed Arabic leave names, breaking the pure-language rule."""

import re

import app.i18n as i18n

ARABIC = re.compile(r"[؀-ۿ]")


def test_every_zh_key_has_an_en_translation():
    missing = [k for k in i18n.ZH if k not in i18n.EN]
    assert missing == [], missing


def test_no_english_value_contains_arabic_script():
    bad = [(k, v) for k, v in i18n.EN.items() if isinstance(v, str) and ARABIC.search(v)]
    assert bad == [], bad[:5]


def test_the_14_leave_type_names_are_translated():
    for key, en in [("إجازة طارئة", "Emergency leave"), ("إجازة غير مدفوعة", "Unpaid leave"),
                    ("إجازة أمومة", "Maternity leave"), ("إجازة أبوة", "Paternity leave"),
                    ("إجازة حج", "Hajj leave"), ("سنوية", "Annual"), ("مرضية", "Sick"),
                    ("طارئة", "Emergency"), ("غير مدفوعة", "Unpaid"), ("عارضة", "Casual leave"),
                    ("إجازة عارضة", "Casual leave"), ("إجازة عطلة رسمية", "Official holiday leave"),
                    ("عارضة / طارئة", "Casual / emergency"), ("بدون أجر", "Unpaid")]:
        assert i18n.EN.get(key) == en, key
