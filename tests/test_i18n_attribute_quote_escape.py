"""A translation containing a double quote cannot break out of the attribute it is written into."""
from app import i18n


def test_quote_in_translated_attribute_is_escaped(monkeypatch):
    monkeypatch.setattr(i18n, "_translate_value", lambda value, language: 'say "hi" <b>' if value == "اختبار" else value)
    out = i18n.translate_html('<input placeholder="اختبار">', "en")
    assert 'placeholder="say &quot;hi&quot; &lt;b&gt;"' in out and 'placeholder="say "hi"' not in out
