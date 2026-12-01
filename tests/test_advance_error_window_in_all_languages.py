"""The advance-record error keeps its day 15 to 22 window in EN and ZH."""
from app.i18n import translate_text

AR = "تعذر تسجيل السلفة. تحقق من أن تاريخ الطلب بين يوم 15 و22، وأن الموظف نشط، وأن السلفة العادية ضمن الحد المسجل للسلفة إذا كانت عادية."


def test_window_is_kept_in_en_and_zh():
    en, zh = translate_text(AR, "en"), translate_text(AR, "zh")
    assert "15" in en and "22" in en
    assert "15" in zh and "22" in zh
