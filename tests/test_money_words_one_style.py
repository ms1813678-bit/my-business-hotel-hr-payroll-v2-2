"""An amount in words names the currency unless the sentence around it already does (Instinct, 10 Dec 2026).

History, because this file used to pin the opposite rule and failed two tests on 615f2ab8:
- 15:12  Instinct: default `unit=False`, every caller leaves the currency out (this file's first form, b95974c0 / 1a6624e1).
- 16:06:17  Instinct, after rendering the printed sheets: the payslip and the advance form printed "فقط ستة آلاف وسبعمائة لا غير"
  with no «جنيه», and the Chinese without «埃及镑». The certificate is the exception, because its own sentence already
  says «جنيه مصري فقط» / «埃及镑» / "Egyptian Pounds" and naming it twice would print it twice.
- 16:09:49  Instinct, changing his own decision: the DEFAULT is `unit=True`, so a caller that forgets the flag prints a full
  sentence, not a short one that goes to a bank; the exception is written out by name.
There is NO decision by the hotel owner on this. It is a wording correction ordered by Instinct: an amount in words on a bank
paper has to name its currency, or the figure is incomplete. This file was not updated when the default flipped (missed
in ccb2673b, my mistake).

The exceptions are pinned by name instead of by a comment next to them: a comment is copied with the line, a new
`unit=False` that nobody pins fails here, and a pinned one that disappears fails here too.
"""
import ast
import inspect
import pathlib
from decimal import Decimal

from app.salary_words import currency_words, currency_words_en

ROOT = pathlib.Path(__file__).resolve().parents[1]

# (file, function called, the function it is called in): the certificate's own sentence names the currency.
UNIT_FALSE_SITES = {
    ('app/salary_certificate.py', 'currency_words', 'certificate_source'),
    ('app/salary_certificate_text.py', 'currency_words', 'words_from_amount'),
    ('app/salary_certificate_text.py', 'currency_words_en', 'paragraphs'),
}


def _unit_false_sites():
    found = set()
    for path in sorted((ROOT / 'app').rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or getattr(node.func, 'id', '') not in ('currency_words', 'currency_words_en'):
                continue
            for keyword in node.keywords:
                if keyword.arg == 'unit' and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is True):
                    owner = node
                    while owner in parents and not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        owner = parents[owner]
                    found.add((path.relative_to(ROOT).as_posix(), node.func.id, getattr(owner, 'name', '<module>')))
    return found


def test_the_currency_name_is_inside_the_words_by_default():
    assert inspect.signature(currency_words).parameters['unit'].default is True
    assert inspect.signature(currency_words_en).parameters['unit'].default is True
    assert 'جنيهان' in currency_words(Decimal('5002'))[0]
    assert currency_words(Decimal('5002'), unit=False)[0] == 'خمسة آلاف واثنان لا غير'


def test_the_only_callers_that_leave_the_currency_out_are_the_pinned_certificate_ones():
    found = _unit_false_sites()
    assert found == UNIT_FALSE_SITES, (
        'leaving the currency out now but not pinned: ' + repr(sorted(found - UNIT_FALSE_SITES))
        + '; pinned but no longer leaving it out: ' + repr(sorted(UNIT_FALSE_SITES - found)))
