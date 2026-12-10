"""The backend i18n gate (Main, 9 Dec 2026): a refusal with no owner sentence, and a label with no other language,
must fail the cycle instead of reaching a screen.

The gate reads the code, so the test points it at a directory holding one injected refusal: that is the only way to show
it fails on an unlisted code and passes once the code is listed.

What it does not prove: which sentence a screen prints for a code it does know, which each screen's own test covers.
"""
import textwrap

import pytest

from scripts.i18n_backend_audit import audit, check

UNLISTED = "an_injected_refusal_with_no_sentence"


def _app_dir(tmp_path, monkeypatch, raise_code):
    module = tmp_path / "injected_routes.py"
    module.write_text(textwrap.dedent(f'''
        from app.refusal_messages import owner_message


        def page():
            raise ValueError({raise_code!r})


        def handler(exc):
            return owner_message(exc)
    '''), encoding="utf-8")
    return tmp_path


def test_an_unlisted_refusal_code_fails_the_gate(tmp_path):
    problems = check(audit(_app_dir(tmp_path, None, UNLISTED)))
    assert [p for p in problems if p[1] == UNLISTED], problems


def test_a_listed_refusal_code_passes_the_gate(tmp_path, monkeypatch):
    import app.refusal_messages as refusal_messages

    monkeypatch.setitem(refusal_messages.GENERIC_ON_PURPOSE, UNLISTED, "injected for this test only")
    problems = check(audit(_app_dir(tmp_path, monkeypatch, UNLISTED)))
    assert [p for p in problems if p[1] == UNLISTED] == [], problems


def test_every_internal_refusal_in_this_tree_is_either_worded_or_listed():
    """The real tree: an internal refusal text may not sit in neither table.

    The refusal *codes* follow the same rule, and the gate reports them in its own group. Nine codes in app/main.py still
    have no sentence: their Arabic is with Main for the owner's wording, and the CI step for this gate goes in when they
    land. Until then this test holds the internal texts at zero, which is what makes the group meaningful.
    """
    unlisted = [p for p in check(audit()) if p[0] == "internal_texts"]
    assert unlisted == [], unlisted


def test_a_label_map_value_with_no_catalog_entry_fails_the_gate(tmp_path):
    """`TYPE_LABELS_AR['installment'] = 'أقساط'` reached the owner as Arabic on the English page (Main, 10 Dec 2026).

    A dict of labels raises no refusal and its values are not codes, so no other group sees it. The value here is a word
    nothing else in the catalog carries, so the gate has to report it from the map alone.
    """
    (tmp_path / "injected_labels.py").write_text(
        'X_LABELS_AR = {"a": "كلمة بلا ترجمة", "b": "WeChat"}\n', encoding="utf-8")
    problems = [p for p in check(audit(tmp_path)) if p[0] == "label_maps"]
    assert [p for p in problems if p[1] == "كلمة بلا ترجمة"], problems
    assert [p for p in problems if p[1] == "WeChat"] == [], problems


def test_every_stored_code_label_reads_in_the_request_language():
    """The catalog entry is half of it: `code_label` has to find it at runtime for the language asked for.

    This is the path the assistant's answer text takes (`app/ai_hr_queries.py`), which is where "أقساط" reached the
    English and Chinese answers (Main, 10 Dec 2026).
    """
    import re

    from app.audit_display import KIND_LABELS_AR, STATUS_LABELS_AR, TYPE_LABELS_AR, code_label
    from app.payment_methods import METHOD_LABELS_AR

    arabic = re.compile("[\u0600-\u06ff]")
    for labels in (STATUS_LABELS_AR, TYPE_LABELS_AR, KIND_LABELS_AR, METHOD_LABELS_AR):
        for code in labels:
            # Arabic prints what the map holds, brand names included: "WeChat" stays "WeChat".
            assert code_label(labels, code, "ar") == labels[code], code
            for language in ("en", "zh"):
                printed = code_label(labels, code, language)
                assert printed and not arabic.search(printed), (code, language, printed)


def test_a_label_map_is_found_by_shape_not_by_name(tmp_path):
    """`part_labels`, `DONE_TEXT` and the assistant's own refusals are label tables with ordinary names.

    The first version of this group matched the name `*_LABELS_AR` and covered 8 maps while the tree held 50, so a
    value like "تم اعتماد البند." could reach the English page as Arabic (Main, 10 Dec 2026).
    """
    (tmp_path / "injected_shape.py").write_text(
        'part_labels = {"a": "كلمة بلا ترجمة في خريطة بلا اسم معروف", "b": "كلمة تانية بلا ترجمة"}\n',
        encoding="utf-8")
    problems = [p for p in check(audit(tmp_path)) if p[0] == "label_maps"]
    assert [p for p in problems if p[1] == "كلمة بلا ترجمة في خريطة بلا اسم معروف"], problems


def test_an_exclusion_whose_map_is_gone_fails_the_gate(tmp_path, monkeypatch):
    """An exclusion list that outlives its reason keeps the gate quiet about a map nobody prints any more."""
    from scripts import i18n_backend_audit

    monkeypatch.setitem(i18n_backend_audit.NOT_PRINTED, "app/nowhere.py:GONE_LABELS_AR", "injected for this test only")
    problems = [p for p in check(audit(tmp_path)) if p[0] == "label_maps"]
    assert [p for p in problems if p[1] == "exclusion app/nowhere.py:GONE_LABELS_AR"], problems


def test_the_sync_conflict_list_follows_the_check_constraint(tmp_path):
    """A new reason added to the constraint in `app/models.py` must reach the gate without anyone editing it.

    Without this, the list in the gate could go stale the day someone adds a sixth conflict reason, and the gate would
    keep saying the five it knows about are fine.
    """
    from scripts.i18n_backend_audit import codes_from_constraint

    source = '''CheckConstraint(
            "reason IN ('same_field_changed', 'delete_against_edit', 'edit_on_deleted', 'create_on_deleted',"
            " 'unique_collision', 'a_new_reason')",
            name="ck_sync_conflicts_reason"),'''
    assert codes_from_constraint(source) == [
        "same_field_changed", "delete_against_edit", "edit_on_deleted", "create_on_deleted", "unique_collision",
        "a_new_reason",
    ]


def test_a_refusal_the_owner_can_fix_prints_its_own_sentence():
    """`Explicit review required.` and `Invalid employee or leave type.` are inputs the owner can correct, so they carry
    their own sentence instead of the generic line (Main, 9 Dec 2026)."""
    from app.refusal_messages import (
        BALANCE_SENTENCES, OVERTIME_SENTENCES, GENERIC_SENTENCE, owner_message, sentence_for_code,
    )

    for text, table in (
        ("Explicit review required.", OVERTIME_SENTENCES),
        ("Invalid employee or leave type.", BALANCE_SENTENCES),
    ):
        code, sentence = owner_message(ValueError(text))
        assert code != "1", text
        assert sentence and sentence != GENERIC_SENTENCE, text
        assert sentence_for_code(code, table) == sentence, text
        assert text not in __import__("app.refusal_messages", fromlist=["x"]).GENERIC_ON_PURPOSE, text


# The gate on this repository, not on a temporary folder: the temporary folder proves the rule fires, this proves the
# code ships clean. Every group must be empty: a new code, label or detail with no wording fails here instead of growing
# a silent list (Main, 10 Dec 2026: "خلّي البوابة تعرف تفشل").
def test_the_repository_itself_ships_no_raw_code_or_untranslated_detail():
    result = audit()
    assert result["action_labels"] == {}
    assert result["unlabelled_actions"] == {}
    assert result["sync_conflicts"] == {}
    assert result["audit_reasons"] == {}
    assert result["http_details"] == {}
    assert result["refusal_codes"] == {}, sorted(result["refusal_codes"])
    assert result["label_maps"] == {}, sorted(result["label_maps"])
