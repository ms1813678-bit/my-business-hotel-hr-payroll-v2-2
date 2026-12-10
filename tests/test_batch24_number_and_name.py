"""Items (أ) and (ب) of the 24-item batch: a sheet whose number is wrong, and a sheet whose name is wrong.

Each test fails against the head before its fix (review, 10 Dec 2026).
"""
import re
from decimal import Decimal

import pytest


def test_a_zero_reversal_is_not_read_as_a_zero_decision():
    """`PREFIX` held 'zero' before 'zero_reversal', so every reversal was classified as a zero decision."""
    from app.leave_year2_recorded_source_v2 import PREFIX_ORDER

    key = "leave_zero_reversal:abc"
    kind = next((k for k, prefix in PREFIX_ORDER if key.startswith(prefix)), None)
    assert kind == "zero_reversal"


def test_two_long_sheet_titles_do_not_land_on_the_same_name():
    from io import BytesIO

    from openpyxl import Workbook, load_workbook

    from app.bilingual_reports import _flatten_workbook

    book = Workbook()
    first = book.active
    first.title = "A" * 40 + " one"
    second = book.create_sheet("A" * 40 + " two")
    out = _flatten_workbook(_save(book))
    titles = [sheet.title for sheet in load_workbook(BytesIO(out)).worksheets]
    assert len(titles) == 2 and titles[0] != titles[1]
    assert all(len(title) <= 31 for title in titles)


def _save(book):
    from io import BytesIO

    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_the_form_patterns_refuse_a_stray_space_the_server_refuses():
    from app.name_rules import (ARABIC_NAME_PATTERN, ARABIC_NAME_RE, ENGLISH_TEXT_PATTERN, ENGLISH_TEXT_RE,
                                arabic_name_ok, english_text_ok)

    arabic = re.compile(ARABIC_NAME_PATTERN)
    english = re.compile(ENGLISH_TEXT_PATTERN)
    for value in ("محمد سعيد ", " محمد سعيد"):
        # The browser pattern and the server rule refuse the same raw value; the server then trims, which is why
        # arabic_name_ok accepts it - the defect was the pattern, not the trim.
        assert not arabic.match(value), value
        assert not ARABIC_NAME_RE.match(value), value
    assert arabic.match("محمد سعيد")
    for value in ("Front Office ", " Front Office"):
        assert not english.match(value), value
        assert not ENGLISH_TEXT_RE.match(value), value
    assert english.match("Front Office (Night)")


def test_the_alef_is_spelled_the_same_at_the_start_of_a_word():
    from app.ar_translit import transliterate

    assert transliterate("أحمد") == "Ahmed"
    assert transliterate("اسلام") == "Islam"


def test_a_print_with_an_unreadable_spool_record_still_records_the_print(tmp_path):
    """The sheet is in the tray; a record damaged during the print must not lose the fact that it printed."""
    import json

    from app import direct_print as dp
    from tests.test_direct_print import XLSX, Runner

    token = dp.stage(XLSX, "r.xlsx", spool=tmp_path)
    record = tmp_path / (token + ".json")

    class Damaging(Runner):
        def __call__(self, args, *, env=None, timeout=60):
            result = super().__call__(args, env=env, timeout=timeout)
            if "Win32_Printer" not in args[-1]:
                record.write_text("{not json", encoding="utf-8")
            return result

    dp.send(token, "Kitchen", spool=tmp_path, runner=Damaging(code=0), sumatra=None, windows=True)
    written = json.loads(record.read_text(encoding="utf-8"))
    assert written["printed"] and written["printer"] == "Kitchen"
