"""Unit tests for the generic .docx template fill engine (item 9).

Fixtures are hand-built minimal .docx zips so run boundaries are controlled
exactly; no word processor is involved.
"""
from __future__ import annotations

import zipfile
from io import BytesIO

import pytest

from app.form_engine import TemplateFillError, fill_template, list_placeholders

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
_DOC_OPEN = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    "<w:body>"
)
_DOC_CLOSE = "</w:body></w:document>"


def make_docx(body_xml: str, extra_parts: dict[str, str] | None = None) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("word/document.xml", _DOC_OPEN + body_xml + _DOC_CLOSE)
        archive.writestr("word/media/logo.png", b"\x89PNG-not-really")
        for name, content in (extra_parts or {}).items():
            archive.writestr(name, content)
    return buffer.getvalue()


def para(*runs: str) -> str:
    return "<w:p>" + "".join(f"<w:r><w:t>{run}</w:t></w:r>" for run in runs) + "</w:p>"


def document_xml(docx_bytes: bytes) -> str:
    with zipfile.ZipFile(BytesIO(docx_bytes)) as archive:
        return archive.read("word/document.xml").decode("utf-8")


def visible_text(xml: str) -> str:
    import re

    return "".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", xml, re.DOTALL))


def test_fills_single_run_placeholder():
    template = make_docx(para("الاسم: {{employee_name}}"))
    result = fill_template(template, {"employee_name": "موظف تجريبي"})
    assert "الاسم: موظف تجريبي" in visible_text(document_xml(result))


def test_fills_placeholder_split_across_runs_and_keeps_other_runs():
    template = make_docx(para("قبل ", "{{employee", "_name}}", " بعد"))
    result = fill_template(template, {"employee_name": "موظف تجريبي"})
    xml = document_xml(result)
    assert "قبل موظف تجريبي بعد" in visible_text(xml)
    # the untouched runs keep their exact original markup
    assert "<w:t>قبل </w:t>" in xml
    assert "<w:t> بعد</w:t>" in xml


def test_fills_two_placeholders_in_one_run():
    template = make_docx(para("{{first}} و {{second}}"))
    result = fill_template(template, {"first": "أ", "second": "ب"})
    assert "أ و ب" in visible_text(document_xml(result))


def test_values_are_xml_escaped():
    template = make_docx(para("{{note}}"))
    result = fill_template(template, {"note": "أ & ب <ج>"})
    xml = document_xml(result)
    assert "أ &amp; ب &lt;ج&gt;" in xml
    assert "<w:t>أ & ب" not in xml


def test_replacement_run_gets_space_preserve():
    template = make_docx(para("{{note}}"))
    result = fill_template(template, {"note": " مسافة "})
    xml = document_xml(result)
    assert '<w:t xml:space="preserve"> مسافة </w:t>' in xml


def test_fills_header_and_footer_parts():
    template = make_docx(
        para("{{name}}"),
        {
            "word/header1.xml": _DOC_OPEN + para("ترويسة {{name}}") + _DOC_CLOSE,
            "word/footer1.xml": _DOC_OPEN + para("تذييل {{name}}") + _DOC_CLOSE,
        },
    )
    result = fill_template(template, {"name": "تجريبي"})
    with zipfile.ZipFile(BytesIO(result)) as archive:
        assert "ترويسة تجريبي" in visible_text(archive.read("word/header1.xml").decode())
        assert "تذييل تجريبي" in visible_text(archive.read("word/footer1.xml").decode())


def test_non_text_parts_copied_byte_identical():
    template = make_docx(para("{{name}}"))
    result = fill_template(template, {"name": "x"})
    with zipfile.ZipFile(BytesIO(result)) as archive:
        assert archive.read("word/media/logo.png") == b"\x89PNG-not-really"


def test_missing_value_raises_with_placeholder_name():
    template = make_docx(para("{{employee_name}}"))
    with pytest.raises(TemplateFillError, match="employee_name"):
        fill_template(template, {})


def test_extra_value_raises_with_key_name():
    template = make_docx(para("{{employee_name}}"))
    with pytest.raises(TemplateFillError, match="salary"):
        fill_template(template, {"employee_name": "x", "salary": "1"})


def test_not_a_docx_raises():
    with pytest.raises(TemplateFillError):
        fill_template(b"not a zip", {})


def test_template_without_placeholders_needs_no_values():
    template = make_docx(para("نص ثابت"))
    result = fill_template(template, {})
    assert "نص ثابت" in visible_text(document_xml(result))


def test_list_placeholders_across_parts_and_runs():
    template = make_docx(
        para("{{employee", "_name}} و {{date}}"),
        {"word/footer2.xml": _DOC_OPEN + para("{{page_note}}") + _DOC_CLOSE},
    )
    assert list_placeholders(template) == {"employee_name", "date", "page_note"}


def test_list_placeholders_rejects_non_docx():
    with pytest.raises(TemplateFillError):
        list_placeholders(b"plain bytes")

def test_a_part_that_is_not_utf8_is_refused_in_words_not_a_crash():
    """`decode("utf-8")` on a part in another encoding raised UnicodeDecodeError, which is not a TemplateFillError, so
    the archive answered 500 (review D14, 16 Dec 2026)."""
    from io import BytesIO
    from zipfile import ZipFile, ZIP_DEFLATED

    import pytest as _pytest

    from app.form_engine import TemplateFillError, list_placeholders

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "<w:t>ok</w:t>".encode("utf-8"))
        archive.writestr("word/header1.xml", "نص عربي".encode("cp1256"))    # a legacy Arabic encoding
    with _pytest.raises(TemplateFillError):
        list_placeholders(buffer.getvalue())
