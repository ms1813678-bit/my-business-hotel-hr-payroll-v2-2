"""The experience certificate paragraph is Mo's final text (relayed by Main, 5 Dec 2026): exact in each language."""
from datetime import date

import pytest

from app import experience_certificate_text as t

ARGS = dict(name="Test Person", job_title="Receptionist", start_date=date(2025, 1, 5), end_date=date(2026, 11, 30))


def test_arabic_is_exact():
    assert t.paragraph("ar", **ARGS) == (
        "تشهد إدارة فندق M.Y. Business Hotel بأن السيد/السيدة Test Person قد عمل لدينا بوظيفة Receptionist "
        "خلال الفترة من 05 / 01 / 2025 إلى 30 / 11 / 2026، وقد اتسم خلالها بالكفاءة والالتزام في أداء عمله. "
        "وقد صدرت هذه الشهادة بناءً على طلبه، دون أدنى مسئولية على الفندق.")


def test_english_is_exact():
    assert t.paragraph("en", **ARGS) == (
        "This is to certify that Mr./Ms. Test Person was employed by M.Y. Business Hotel as Receptionist "
        "from 05/01/2025 to 30/11/2026. During this period, their performance and conduct were satisfactory. "
        "This certificate is issued at their request and without any liability on the part of the hotel.")


def test_chinese_is_exact():
    assert t.paragraph("zh", **ARGS) == (
        "兹证明 Test Person 于 2025年1月5日 至 2026年11月30日 期间在本酒店担任 Receptionist，"
        "任职期间工作表现良好。本证明应本人要求出具，酒店不承担任何责任。")


def test_no_reason_for_leaving_and_hotel_name_is_english_everywhere():
    for language, text in t.TEXT.items():
        assert "{reason}" not in text and "reason" not in text.lower()
        # The Chinese text, as given, says 本酒店 and names no hotel; Arabic and English name it in English.
        assert ("{hotel}" in text) == (language != "zh")
    assert t.HOTEL_NAME == "M.Y. Business Hotel"


def test_bad_input_is_refused():
    with pytest.raises(ValueError):
        t.paragraph("ar", **{**ARGS, "start_date": date(2027, 1, 1)})
    with pytest.raises(ValueError):
        t.paragraph("ar", **{**ARGS, "name": " "})
