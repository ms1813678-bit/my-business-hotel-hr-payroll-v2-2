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
# code ships clean. The nine refusal codes below are the known family raised in app/main.py (open items, item 3: the raw
# codes). They are pinned, so a tenth code fails here instead of reaching a screen.
KNOWN_UNLABELLED_REFUSALS = {
    "attendance_import_issue_not_found",
    "invalid_report_export",
    "no_employee_identifiers_configured",
    "security_department_must_have_at_least_two_active_employees",
    "security_department_not_configured",
    "security_employee_identifiers_are_ambiguous_for_excel_mapping",
    "security_employee_identifiers_must_resolve_to_at_least_two_employees",
    "security_roster_day_not_ready_for_approval",
    "unsupported_attendance_source_type",
}


def test_the_repository_itself_ships_no_raw_code_or_untranslated_detail():
    result = audit()
    assert result["action_labels"] == {}
    assert result["unlabelled_actions"] == {}
    assert result["sync_conflicts"] == {}
    assert result["audit_reasons"] == {}
    assert result["http_details"] == {}
    assert set(result["refusal_codes"]) == KNOWN_UNLABELLED_REFUSALS, sorted(result["refusal_codes"])
