"""The Chinese block prints the generated Latin spelling, and the stored name beside it only when that name is Latin too.

The Latin spelling is generated from the Arabic name and the generator gets it wrong (Marwa came out as Marua). Mo
delegated the choice on 10 Dec 2026 («انت اختار»), and option 2 was chosen for that reason: the name the record holds
stays where whoever prints the certificate can compare it against the generated spelling before it reaches the bank.

What the rule allows, measured here:
  - the generated Latin spelling is always in the Chinese block;
  - the stored name prints in brackets beside it when that name carries no Arabic letters - two Latin names are not a
    mixed block, and that is the case where the comparison is worth making;
  - a stored name that carries Arabic is dropped from the Chinese block: Arabic letters inside the Chinese sentence break
    the rule that each block speaks its own language, and that name is on the same sheet in the Arabic block.
The Chinese UI prints the same Arabic + Chinese sheet (Mo, 2 Dec 2026), so a Chinese certificate carries the Arabic block
too. The English-UI certificate prints the English block alone, and that sheet has no Arabic on it.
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


def test_the_chinese_block_carries_the_latin_name_and_no_arabic():
    arabic, chinese, _english = _lines()
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "Marwa Mohamed" in sentence
    assert "مروة محمد" not in sentence
    assert not any("\u0600" <= c <= "\u06ff" for line in chinese for c in line), chinese
    # The Arabic name is still on the sheet, in the block that belongs to it.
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


def test_the_printed_sheet_carries_both_names_so_a_bad_latin_spelling_is_caught():
    """Option 2's purpose, measured: both names are on the sheet, in the blocks that belong to them."""
    printed = sheets(dict(VALUES))
    blocks = dict(printed)
    assert [name for name, _lines in printed] == ["ar", "zh"], printed
    assert "مروة محمد" in " ".join(blocks["ar"]), blocks["ar"]
    assert "Marwa Mohamed" in " ".join(blocks["zh"]), blocks["zh"]
    # The Chinese block on the same sheet stays free of Arabic letters while the sheet as a whole carries the name.
    assert not _arabic_letters(blocks["zh"]), blocks["zh"]
    assert _arabic_letters(blocks["ar"]), blocks["ar"]


def test_a_chinese_ui_certificate_prints_the_same_sheet_and_keeps_the_arabic_name_on_it():
    """The Chinese UI shares the Arabic + Chinese sheet (Mo, 2 Dec 2026), so the name is there to compare in that UI too."""
    printed = sheets(dict(VALUES), "zh")
    blocks = dict(printed)
    assert [name for name, _lines in printed] == ["ar", "zh"], printed
    assert "مروة محمد" in " ".join(blocks["ar"]), blocks["ar"]
    assert not _arabic_letters(blocks["zh"]), blocks["zh"]
    assert "Marwa Mohamed" in " ".join(blocks["zh"]), blocks["zh"]


def test_the_english_ui_certificate_prints_the_latin_name_with_no_arabic_on_the_sheet():
    printed = sheets(dict(VALUES), "en")
    assert [name for name, _lines in printed] == ["en"], printed
    assert "Marwa Mohamed" in " ".join(printed[0][1]), printed[0][1]
    assert not _arabic_letters(printed[0][1]), printed[0][1]


def test_a_stored_latin_name_prints_in_brackets_beside_the_generated_spelling():
    """HR typed one Latin spelling and the record holds another: both print, so the printer sees the difference."""
    values = dict(VALUES, employee_name="PG Employee", latin_name="Synthetic Employee")
    arabic, chinese, _english = paragraphs(values)
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "Synthetic Employee (PG Employee)" in sentence, sentence
    assert not _arabic_letters(chinese), chinese
    # The Arabic block prints the name the record holds, which here is the Latin one HR typed.
    assert "PG Employee" in " ".join(arabic), arabic


def test_a_stored_name_that_is_already_the_printed_spelling_is_not_repeated():
    values = dict(VALUES, employee_name="Test Person", latin_name="")
    _arabic, chinese, _english = paragraphs(values)
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "Test Person" in sentence, sentence
    assert "Test Person (Test Person)" not in sentence, sentence
