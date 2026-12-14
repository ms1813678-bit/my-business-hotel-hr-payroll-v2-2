"""The matcher behind the dead-branch guard, pinned in both directions.

A guard is only a guard if it refuses. The first version of `scripts/error_codes_ast.py` accepted any string that
looked like a code: 3439 strings, so it almost never refused, and it would have reported the tree clean while reading
half of it (11 Dec 2026). The number was caught by eye that day; six months from now nobody will be looking. These
cases are the boundary: four places that are a code being sent, three that are not.
"""
import pytest

from scripts.error_codes_ast import codes_in_source

SENT = [
    ('a code inside a URL string', 'RedirectResponse("/payroll/runs/1?error=deduction")', {'deduction'}),
    ('a code inside an f-string', 'def f(run_id):\n    return f"/payroll/runs/{run_id}?error={\'paid_blocked\'}"',
     {'paid_blocked'}),
    ('a code under the error key of a dict', 'q = {"error": "reverse_reason"}', {'reverse_reason'}),
    ('a code assigned to a name called code', 'code = "overtime_hours"', {'overtime_hours'}),
    ('a code as the first argument of render', 'render("wrong_current", status_code=400)', {'wrong_current'}),
    ('a code assigned to a name called error', 'error = "name"', {'name'}),
    ('a code assigned to a name that is interpolated into the URL',
     ('def route(text):\n    reason = ("create_exists" if "already exists" in text else "create")\n'
      '    return f"/payroll?error={reason}"'),
     {'create_exists', 'create'}),
]

NOT_SENT = [
    ('a string that merely looks like a code', 'label = "deduction_reason"', set()),
    ('a comment that mentions a code', '# ?error=ghost_code\nvalue = 1', set()),
    ('a code as a log argument', 'logging.warning("deduction")', set()),
    ('a code in a dict under another key', 'q = {"reason": "overtime_hours"}', set()),
    ('a code assigned to an unrelated name', 'label = "deduction_reason"', set()),
    # Measured on 14 Dec 2026, when five new amount codes sat in a dictionary and were read through .get(): the guard
    # saw only the default literal beside them and reported the five as branches nothing sends (Windows shards on
    # 3afce813). A code that is only a dictionary value is not a send, so it belongs on this side of the boundary and
    # the caller has to assign it to a name the matcher reads.
    ('a code that is only a dictionary value, read through .get()',
     ('_CODES = {"too_many": "request_amount_decimals"}\n'
      'code = _CODES.get(reason, "request_amount_invalid")'),
     {'request_amount_invalid'}),
]


@pytest.mark.parametrize('description, source, expected', SENT)
def test_a_code_being_sent_is_seen(description, source, expected):
    assert codes_in_source(source) == expected, description


@pytest.mark.parametrize('description, source, expected', NOT_SENT)
def test_something_that_only_looks_like_a_send_is_not_counted(description, source, expected):
    """If any of these counts, the matcher is too wide and the guard passes without looking."""
    assert codes_in_source(source) == expected, description


# --- the guard itself: every code a template handles is a code the application sends -----------------------------

# The reviewer's independent count on 11 Dec 2026: 154 branch codes across 13 templates, 4 dead. Two more codes come
# out of the same measurement - `reject` and `request` - and nothing in the app produces them either, so they are
# pinned as unexplained rather than quietly dropped: either they are dead too, or they are produced by a mechanism
# nobody has named yet, and that is a question for the reviewer, not a wider net.
PINNED_ORPHANS: dict[str, str] = {}
# Emptied on 11 Dec 2026: the five codes that sat here are removed with their sentences, not explained. `paid_blocked`
# and `approve_inactive` were split into the codes the workflow really raises, `overdraft` never had a sender (the
# state goes to /leave?overdraft={id}), and `request` and `reject` lost their senders when the two advance routes began
# sending the engine's own code. A dead code's sentence is a sentence for a state that cannot happen: it takes room in
# translation and review and reads as coverage that is not there. tests/test_dead_codes_are_gone.py keeps them out.


def test_every_code_a_template_handles_is_a_code_the_app_sends():
    """Two independent sources have to agree: the codes the templates branch on and the codes the app can send. A code
    with a branch and no sender is a sentence nobody can read, and a place the next reader believes is wired
    (reviewer, 11 Dec 2026). The branch count reads both shapes, `error == "x"` and `error in (...)`, because reading
    only the first undercounted the tree by 25."""
    import pathlib

    from scripts.error_codes_ast import all_sent, codes_handled

    root = pathlib.Path(__file__).resolve().parents[1]
    handled = codes_handled(root / 'app/templates')
    # A floor, not a guard: it catches a scanner that stopped reading a shape (the count collapses), and it is low
    # enough that removing dead branches - which is the point - does not trip it. The guard is the orphan set below.
    assert sum(len(codes) for codes in handled.values()) >= 150, (
        'the branch count collapsed, so the template scan is missing a shape: '
        + str({name: len(codes) for name, codes in handled.items()}))
    sent = all_sent(root)

    orphans = sorted(code for code in set().union(*handled.values()) if code not in sent)
    new = sorted(set(orphans) - set(PINNED_ORPHANS))
    gone = sorted(set(PINNED_ORPHANS) - set(orphans))
    assert not new, ('these codes have a branch on a template and nothing sends them: ' + ', '.join(new))
    assert not gone, ('these codes are no longer orphans, so the pinned list is out of date: ' + ', '.join(gone))


def test_every_declared_external_source_proves_itself():
    """The external-source list is the dangerous part: an entry nobody checks becomes a place to hide a dead code.
    Each entry names a mechanism, a file and a symbol, and must produce at least one code."""
    import pathlib

    from scripts.error_codes_ast import EXTERNAL_SOURCES, external_codes

    root = pathlib.Path(__file__).resolve().parents[1]
    found = external_codes(root)
    assert set(found) == {label for label, _file, _symbol in EXTERNAL_SOURCES}
    for label, codes in found.items():
        assert codes, label
