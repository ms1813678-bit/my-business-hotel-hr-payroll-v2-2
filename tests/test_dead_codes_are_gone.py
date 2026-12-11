"""The five dead refusal codes stay gone: no branch, and no sentence left behind for a state that cannot happen.

Each of these had a branch on a screen and nothing in the application that could send it (reviewer, 11 Dec 2026):
`paid_blocked` and `approve_inactive` were split into the codes the advance workflow really raises, `overdraft` never
had a sender (that state goes to /leave?overdraft={record_id}), and `request` and `reject` lost their senders when the
two advance routes began sending the engine's own code. The branch, the rule sentence and the orphan pin went together.

This is the guard against them coming back by habit: a branch with no sender reads as a wired screen to the next
reader, and its sentence takes room in translation and review for a state that cannot happen.

Mutation: restore `{% elif error == "reject" %}` to app/templates/advances.html and this file fails by name.
"""
import pathlib

import pytest

DEAD = ("paid_blocked", "approve_inactive", "overdraft", "request", "reject")
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _templates():
    return sorted((ROOT / "app" / "templates").glob("*.html"))


@pytest.mark.parametrize("code", DEAD)
def test_no_template_branches_on_the_code(code):
    hits = []
    for template in _templates():
        for number, line in enumerate(template.read_text(encoding="utf-8").splitlines(), start=1):
            if "error ==" not in line and "error in" not in line:
                continue
            if f'"{code}"' in line:
                hits.append(f"{template.name}:{number}")
    assert not hits, f"{code} has a branch again and nothing in the application sends it: " + ", ".join(hits)


def test_the_orphan_pin_is_empty_so_a_new_one_cannot_be_whitelisted_silently():
    from tests.test_error_code_guard import PINNED_ORPHANS

    assert PINNED_ORPHANS == {}, (
        "a pinned orphan is a sentence nobody can read; if a code has no sender it goes, and if it has one the route "
        "sends it and the pin comes off")
