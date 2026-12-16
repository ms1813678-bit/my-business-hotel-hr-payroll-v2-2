"""Tests for the print-only blank job application form generator (item 11).

The form is printed and filled by hand. It is not connected to the system, so
there is nothing to validate and no data. Standard library only: no database,
no web framework. Run on any machine.
"""
from __future__ import annotations

import ast
import re
import zipfile
from io import BytesIO
from pathlib import Path
from xml.dom import minidom

import pytest

from app import forms_job_application as fja
from app.forms_job_application import (
    LANGUAGES, SECTIONS, SIGN, TITLES, blank_form_filename, build_blank_form, label,
)

_CJK = re.compile(r"[\u4e00-\u9fff]")
_ARABIC = re.compile(r"[\u0600-\u06ff]")
_LATIN = re.compile(r"[A-Za-z]{3,}")
_BRAND = "M.Y. Business Hotel"  # item N (7 Dec 2026): one spelling of the hotel name everywhere
MODULE = Path(fja.__file__)


def doc_xml(docx: bytes) -> str:
    with zipfile.ZipFile(BytesIO(docx)) as z:
        return z.read("word/document.xml").decode("utf-8")


def doc_text(docx: bytes) -> str:
    return " ".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", doc_xml(docx), re.DOTALL))


def all_labels(language):
    for s in SECTIONS:
        yield s.title[language]
        for f in s.fields:
            yield label(f, language)
        for t in s.tables:
            for c in t.columns:
                yield label(c, language)


# ---- layout definition --------------------------------------------------
def test_four_sections_in_order_and_no_section_for_hr_use():
    assert [s.key for s in SECTIONS] == ["personal", "position", "experience", "references"]
    assert [s.number for s in SECTIONS] == [1, 2, 3, 4]


def test_every_label_exists_in_three_languages():
    for s in SECTIONS:
        assert set(s.title) == set(LANGUAGES)
        for f in list(s.fields) + [c for t in s.tables for c in t.columns]:
            assert set(f.label) == set(LANGUAGES)
            for choice in f.choices:
                assert set(fja.CHOICE_LABELS[choice]) == set(LANGUAGES)


def test_labels_are_pure_per_language():
    for text in all_labels("ar"):
        assert not _CJK.search(text) and not _LATIN.search(text), text
    for text in all_labels("en"):
        assert not _CJK.search(text) and not _ARABIC.search(text), text
    for text in all_labels("zh"):
        assert not _ARABIC.search(text) and not _LATIN.search(text.replace("ID", "")), text


def test_previous_salary_is_the_second_to_last_experience_column():
    table = next(t for s in SECTIONS if s.key == "experience" for t in s.tables)
    assert [c.label["en"] for c in table.columns][-2:] == ["Previous salary", "Reason for leaving"]
    assert table.columns[-2].label == {"ar": "الراتب السابق", "en": "Previous salary", "zh": "上一份薪资"}


# ---- generated document -------------------------------------------------
@pytest.mark.parametrize("language", LANGUAGES)
def test_blank_form_is_valid_docx_with_every_label_and_nothing_filled_in(language):
    data = build_blank_form(language)
    minidom.parseString(doc_xml(data))
    with zipfile.ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        assert "word/media/logo.png" in z.namelist()
    text = doc_text(data)
    for item in all_labels(language):
        assert item in text, item
    assert TITLES[language] in text and _BRAND in text
    assert "{{" not in text


@pytest.mark.parametrize("language", LANGUAGES)
def test_hotel_name_is_english_in_every_language(language):
    assert doc_text(build_blank_form(language)).count(_BRAND) == 1


def test_form_language_is_pure_apart_from_the_hotel_name():
    ar, en, zh = (doc_text(build_blank_form(l)).replace(_BRAND, "") for l in LANGUAGES)
    assert _ARABIC.search(ar) and not _CJK.search(ar) and not _LATIN.search(ar)
    assert not _ARABIC.search(en) and not _CJK.search(en)
    assert _CJK.search(zh) and not _ARABIC.search(zh) and not _LATIN.search(zh.replace("ID", ""))


def test_arabic_form_is_right_to_left_and_others_are_not():
    ar, en = doc_xml(build_blank_form("ar")), doc_xml(build_blank_form("en"))
    assert "<w:bidi/>" in ar and "<w:bidiVisual/>" in ar
    assert "<w:bidi/>" not in en and "<w:bidiVisual/>" not in en


@pytest.mark.parametrize("language", LANGUAGES)
def test_letterhead_has_logo_name_title_and_no_border_or_bar(language):
    xml = doc_xml(build_blank_form(language))
    first_table = xml[xml.index("<w:tbl>"):xml.index("</w:tbl>")]
    assert "<a:blip" in first_table and "w:tblBorders" not in first_table and "w:fill=" not in first_table
    assert _BRAND in first_table and TITLES[language] in first_table


def test_logo_is_on_the_start_edge_before_the_name():
    xml = doc_xml(build_blank_form("ar"))
    assert xml.index("<a:blip") < xml.index(_BRAND)


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_hr_section_no_confidentiality_line_and_ends_at_signature(language):
    text = doc_text(build_blank_form(language))
    hr = {"ar": ("خاص بشؤون العاملين", "تاريخ المقابلة"), "en": ("For HR use only", "Interview date"), "zh": ("人事部专用", "面试日期")}[language]
    assert all(h not in text for h in hr)
    assert "confidential" not in text.lower() and "سري" not in text and "保密" not in text
    assert text.rstrip().endswith(SIGN[language][1] + ":")
    assert all(part in text for part in SIGN[language])


def test_one_page_by_construction():
    xml = doc_xml(build_blank_form("ar"))
    assert xml.count('<w:br w:type="page"/>') == 0 and "pageBreakBefore" not in xml
    assert xml.count("<w:sectPr>") == 1
    assert 'w:w="11906" w:h="16838"' in xml  # A4


def test_checkbox_count_matches_choice_fields():
    expected = sum(len(f.choices) for s in SECTIONS for f in s.fields)
    assert expected == 11
    assert doc_text(build_blank_form("en")).count("\u2610") == expected


def test_write_in_rows_are_tall_enough_to_write_by_hand():
    assert fja.ROW_H >= 560
    assert f'w:trHeight w:val="{fja.ROW_H}"' in doc_xml(build_blank_form("ar"))


def test_works_without_logo_and_rejects_bad_input(tmp_path):
    no_logo = build_blank_form("en", logo_path=tmp_path / "missing.png")
    with zipfile.ZipFile(BytesIO(no_logo)) as z:
        assert "word/media/logo.png" not in z.namelist()
    minidom.parseString(doc_xml(no_logo))
    with pytest.raises(ValueError):
        build_blank_form("fr")
    fake = tmp_path / "x.png"
    fake.write_bytes(b"not a png at all")
    with pytest.raises(ValueError):
        build_blank_form("ar", logo_path=fake)


def test_filename_per_language():
    assert [blank_form_filename(l) for l in LANGUAGES] == [f"Job_Application_Form_{l}.docx" for l in LANGUAGES]


# ---- print-only: nothing to store, validate or protect -------------------
def test_module_is_standalone_stdlib_only():
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "struct", "zipfile", "dataclasses", "io", "pathlib", "xml"}


def test_no_validation_or_role_api_remains():
    public = {n for n in dir(fja) if not n.startswith("_")}
    assert not public & {"validate_section", "normalize", "visible_sections", "can_edit", "MESSAGES"}
    assert not hasattr(fja.Field, "required") and "required" not in fja.Field.__dataclass_fields__

def test_a_truncated_logo_is_a_refusal_not_a_server_error(tmp_path):
    """A logo cut after its signature reached `struct.unpack` and the print answered 500 (review D20, 16 Dec 2026)."""
    import pytest as _pytest

    from app.forms_job_application import build_blank_form

    truncated = tmp_path / "logo.png"
    truncated.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)      # 16 bytes: signature and part of the header
    with _pytest.raises(ValueError, match="logo is not a PNG"):
        build_blank_form("ar", logo_path=truncated)

    empty_header = tmp_path / "zero.png"
    empty_header.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + b"\x00" * 8)
    with _pytest.raises(ValueError, match="logo is not a PNG"):
        build_blank_form("ar", logo_path=empty_header)

    not_a_png = tmp_path / "logo.bin"
    not_a_png.write_bytes(b"not a png at all, just bytes")
    with _pytest.raises(ValueError, match="logo is not a PNG"):
        build_blank_form("ar", logo_path=not_a_png)
