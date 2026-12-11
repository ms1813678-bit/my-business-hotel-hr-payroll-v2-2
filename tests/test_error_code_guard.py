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
]

NOT_SENT = [
    ('a string that merely looks like a code', 'label = "deduction_reason"', set()),
    ('a comment that mentions a code', '# ?error=ghost_code\nvalue = 1', set()),
    ('a code as a log argument', 'logging.warning("deduction")', set()),
    ('a code in a dict under another key', 'q = {"reason": "overtime_hours"}', set()),
]


@pytest.mark.parametrize('description, source, expected', SENT)
def test_a_code_being_sent_is_seen(description, source, expected):
    assert codes_in_source(source) == expected, description


@pytest.mark.parametrize('description, source, expected', NOT_SENT)
def test_something_that_only_looks_like_a_send_is_not_counted(description, source, expected):
    """If any of these counts, the matcher is too wide and the guard passes without looking."""
    assert codes_in_source(source) == expected, description
