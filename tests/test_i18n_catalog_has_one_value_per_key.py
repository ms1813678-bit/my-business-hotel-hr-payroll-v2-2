"""EN and ZH catalogs: a key has exactly one value. A later, different value raises instead of silently replacing the first."""
import pytest

from app import i18n


def test_second_different_value_raises():
    catalog = i18n._Catalog("EN", {"مفتاح": "Key"})
    with pytest.raises(i18n.TranslationConflict):
        catalog["مفتاح"] = "Other"
    with pytest.raises(i18n.TranslationConflict):
        catalog.update({"مفتاح": "Other"})
    assert catalog["مفتاح"] == "Key"


def test_same_value_again_is_allowed():
    catalog = i18n._Catalog("EN", {"مفتاح": "Key"})
    catalog["مفتاح"] = "Key"
    catalog.update({"مفتاح": "Key"})
    assert dict(catalog) == {"مفتاح": "Key"}


def test_setdefault_never_replaces_and_records_the_shadowed_value():
    catalog = i18n._Catalog("ZH", {"مفتاح": "键"})
    assert catalog.setdefault("مفتاح", "钥匙") == "键"
    assert catalog.setdefault("جديد", "新") == "新"
    assert catalog.shadowed == [("مفتاح", "钥匙")]


def test_live_tables_are_guarded_and_the_shadowed_list_is_pinned():
    assert isinstance(i18n.EN, i18n._Catalog) and isinstance(i18n.ZH, i18n._Catalog)
    # Different values that setdefault() sources offered for keys already set. They never applied; a new entry
    # here means someone added a second wording for an existing key, so decide which one is meant.
    assert len(i18n.EN.shadowed) == 8
    assert len(i18n.ZH.shadowed) == 10
    assert {k for k, _ in i18n.EN.shadowed} >= {"المسمى الوظيفي", "الراتب الأساسي", "تحويل بنكي"}


def test_pages_keep_their_wording():
    # The wording each page showed before the guard went in is unchanged.
    assert i18n.EN["عرض"] == "Show" and i18n.ZH["عرض"] == "查看"
    assert i18n.EN["من تاريخ"] == "From Date" and i18n.EN["موعد الصرف المخطط:"] == "Scheduled pay date:"
    assert i18n.EN["رقم الدفعة:"] == "Batch #:"
