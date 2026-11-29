"""Patch L: the legacy leave import screen labels the file digest 'البصمة الرقمية:'.

Source of the wording: the owner's own channel message at 29 Nov 2026 09:14:21
("توصيتك", a reply to the label question whose recommendation was this change),
as relayed by the coordinator. The attendance-review label 'البصمة:' (a
fingerprint punch) is deliberately unchanged. This docstring records the
source; it is not itself authority.
"""
from pathlib import Path

from app.i18n import EN, ZH, translate_html

TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates"
IMPORT = (TEMPLATES / "leave_legacy_import.html").read_text(encoding="utf-8")
SNIPPET = "<p>البصمة الرقمية: <bdi>a1b2c3d4…ef01</bdi></p>"


def test_import_template_uses_the_digital_label_and_not_the_old_one():
    assert "البصمة الرقمية: <bdi>" in IMPORT
    assert "<p>البصمة: <bdi>" not in IMPORT


def test_attendance_review_label_is_unchanged():
    review = (TEMPLATES / "attendance_review.html").read_text(encoding="utf-8")
    assert "البصمة:" in review
    assert "البصمة الرقمية" not in review
    assert EN["البصمة:"] == "Fingerprint:"
    assert ZH["البصمة:"] == "指纹打卡："


def test_arabic_bytes_are_exact_and_not_translated():
    assert translate_html(SNIPPET, "ar") == SNIPPET
    assert "البصمة الرقمية:".encode("utf-8") == b"\xd8\xa7\xd9\x84\xd8\xa8\xd8\xb5\xd9\x85\xd8\xa9 \xd8\xa7\xd9\x84\xd8\xb1\xd9\x82\xd9\x85\xd9\x8a\xd8\xa9:"


def test_english_says_file_id_and_never_fingerprint():
    out = translate_html(SNIPPET, "en")
    assert "File ID:" in out and "a1b2c3d4…ef01" in out
    assert "Fingerprint" not in out


def test_chinese_says_file_identifier_and_never_fingerprint():
    out = translate_html(SNIPPET, "zh")
    assert "文件标识：" in out and "a1b2c3d4…ef01" in out
    assert "指纹" not in out
    assert not any("a" <= c.lower() <= "z" for c in out.replace("a1b2c3d4…ef01", "").replace("<p>", "").replace("</p>", "").replace("<bdi>", "").replace("</bdi>", ""))
