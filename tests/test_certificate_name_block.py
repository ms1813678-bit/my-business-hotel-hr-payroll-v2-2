"""The Chinese block prints the name the record holds, and the generated Latin spelling stays in the English sheet.

The Latin spelling is generated from the Arabic name and the generator gets it wrong (Marwa came out as Marua), so the
sheet a bank receives carries the name the record holds beside the block that spells it out. The decision of 5 Dec 2026
is that the Latin name appears in the English certificate only and is taken out of the Chinese one; the code had
reversed it, printing the generated spelling in the Chinese block and dropping a stored Arabic name from it.

What the rule allows, measured here:
  - the Chinese block prints the stored name as it is, Arabic letters included: that is the record, and a Chinese
    certificate carries the Arabic block beside it anyway;
  - the generated Latin spelling never enters the Chinese block;
  - a stored name with no Arabic letters prints as it is - it is the employee's only real name, not a spelling added to
    the block;
  - the English-UI certificate prints the English block alone, with the Latin spelling and no Arabic on the sheet.
The Chinese UI prints the same Arabic + Chinese sheet (Mo, 2 Dec 2026).
"""
from app.salary_certificate_text import paragraphs, sheets

VALUES = {
    "employee_name": "مروة محمد",
    "latin_name": "Marwa Mohamed",
    "national_id": "29001011234567",
    "id_kind": "national",
    "bank_ar": "بنك تجريبي",
    "bank_zh": "示例银行",
    "salary": "6000.00",
    "start_date": "2024-01-01",
    "date": "2026-12-09",
}


def _lines():
    arabic, chinese, english = paragraphs(dict(VALUES))
    return arabic, chinese, english


def test_the_chinese_block_carries_the_stored_name_and_no_generated_spelling():
    arabic, chinese, _english = _lines()
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "مروة محمد" in sentence, sentence
    assert "Marwa Mohamed" not in sentence, sentence
    # The Arabic name is on the sheet in the block that belongs to it, and now in the Chinese sentence as well.
    assert any("مروة محمد" in line for line in arabic), arabic


def test_the_english_block_keeps_the_latin_spelling_alone():
    _arabic, _chinese, english = _lines()
    sentence = next(line for line in english if "This is to certify" in line)
    assert "Marwa Mohamed" in sentence
    assert "مروة محمد" not in sentence


def test_the_arabic_block_keeps_the_arabic_name():
    arabic, _chinese, _english = _lines()
    sentence = next(line for line in arabic if "تشهد إدارة الفندق" in line)
    assert "مروة محمد" in sentence


def _arabic_letters(lines):
    return [c for line in lines for c in line if "\u0600" <= c <= "\u06ff"]


def test_the_chinese_block_prints_the_stored_name_and_never_the_generated_spelling():
    """The name on the record is what the sheet carries; the generated spelling is not in this block."""
    printed = sheets(dict(VALUES))
    blocks = dict(printed)
    assert [name for name, _lines in printed] == ["ar", "zh"], printed
    assert "مروة محمد" in " ".join(blocks["ar"]), blocks["ar"]
    assert "مروة محمد" in " ".join(blocks["zh"]), blocks["zh"]
    assert "Marwa Mohamed" not in " ".join(blocks["zh"]), blocks["zh"]


def test_a_chinese_ui_certificate_prints_the_same_sheet_and_keeps_the_arabic_name_on_it():
    """The Chinese UI shares the Arabic + Chinese sheet (Mo, 2 Dec 2026), and the stored name is on it."""
    printed = sheets(dict(VALUES), "zh")
    blocks = dict(printed)
    assert [name for name, _lines in printed] == ["ar", "zh"], printed
    assert "مروة محمد" in " ".join(blocks["ar"]), blocks["ar"]
    assert "مروة محمد" in " ".join(blocks["zh"]), blocks["zh"]
    assert "Marwa Mohamed" not in " ".join(blocks["zh"]), blocks["zh"]


def test_the_english_ui_certificate_prints_the_latin_name_with_no_arabic_on_the_sheet():
    printed = sheets(dict(VALUES), "en")
    assert [name for name, _lines in printed] == ["en"], printed
    assert "Marwa Mohamed" in " ".join(printed[0][1]), printed[0][1]
    assert not _arabic_letters(printed[0][1]), printed[0][1]


def test_a_stored_latin_name_prints_as_the_only_name_the_record_holds():
    """HR typed a Latin name: it is the record's only real name, so the Chinese block prints it as it is."""
    values = dict(VALUES, employee_name="PG Employee", latin_name="Synthetic Employee")
    arabic, chinese, _english = paragraphs(values)
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "PG Employee" in sentence, sentence
    assert "Synthetic Employee" not in sentence, sentence
    assert "PG Employee" in " ".join(arabic), arabic


def test_a_stored_name_that_is_already_the_printed_spelling_is_not_repeated():
    values = dict(VALUES, employee_name="Test Person", latin_name="")
    _arabic, chinese, _english = paragraphs(values)
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "Test Person" in sentence, sentence
    assert "Test Person (Test Person)" not in sentence, sentence
