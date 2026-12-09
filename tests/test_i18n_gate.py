"""The i18n gate fails the cycle when a screen sentence has no English or Chinese entry.

Mo's rule (30 Nov 2026): three languages, and every page pure in its own. This was checked by eye once and the same
defect came back with the next screen (Main, 9 Dec 2026), so it is measured mechanically instead: `scripts/i18n_audit.py
--check` runs in CI next to the test suite.

Scope, stated so nobody reads more into it: the audit walks the templates and the catalog `translate_html` uses for
rendered screens. It does not see sentences a service returns at runtime (refusal text, status names, stored reason
codes) - that is a different check, and it is why `ai_error_display._REASONS` slipped through while this audit was green.
"""
import importlib.util
from pathlib import Path

from app import i18n

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("i18n_audit", ROOT / "scripts" / "i18n_audit.py")
audit_module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(audit_module)

UNTRANSLATED = "نص تجريبي من غير ترجمة"


def _template(tmp_path):
    (tmp_path / "probe.html").write_text(f"<html><body><p>{UNTRANSLATED}</p></body></html>", encoding="utf-8")
    return tmp_path


def test_the_gate_fails_on_a_sentence_with_no_english_or_chinese_entry(tmp_path):
    problems = audit_module.check(audit_module.audit(_template(tmp_path)))
    assert [(text, language) for text, _files, language in problems] == [(UNTRANSLATED, "en"), (UNTRANSLATED, "zh")]
    assert problems[0][1] == ["probe.html"]


def test_the_same_sentence_passes_once_the_catalog_carries_it(tmp_path, monkeypatch):
    monkeypatch.setitem(i18n.EN, UNTRANSLATED, "A probe sentence")
    monkeypatch.setitem(i18n.ZH, UNTRANSLATED, "一个测试句子")
    assert audit_module.check(audit_module.audit(_template(tmp_path))) == []


def test_the_real_tree_has_no_screen_sentence_missing_a_translation():
    problems = audit_module.check(audit_module.audit())
    assert problems == [], "add the missing entry to app/i18n.py in both languages: " + repr(problems[:5])
