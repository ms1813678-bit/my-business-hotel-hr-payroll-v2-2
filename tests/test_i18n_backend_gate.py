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
