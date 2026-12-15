"""An amount in words always names the currency, and the sentence that prints it never names it again.

History, because this file pinned the opposite rule twice:
- 15:12 10 Dec  Instinct: default `unit=False`, every caller leaves the currency out.
- 16:09 10 Dec  Instinct: the default is `unit=True`, and the certificate is the exception by name, because its own
  sentence already says «جنيه مصري فقط» / «埃及镑» / "Egyptian Pounds".
- 11 Dec  the decision on the reviewer's finding: one style everywhere, the named one. 5,002 read «خمسة آلاف وجنيهان»
  on the receipt and the advance form and «خمسة آلاف واثنان» on the certificate, which goes to a bank. The certificate
  without the currency name is the ambiguous one, so the certificate says «جنيهان» too.
- 15 Dec  a reviewer of the printed sheet found the opposite defect: the certificate now printed «1,202» with no currency
  beside it, because the sentence gave its currency name up when the words took it. A figure handed to a bank names its
  currency, and the certificate names it twice on purpose - once beside the figure, once in the words. The certificate is
  the one place the sentence keeps the name, and the guard below says so by name.

So there is no flag left to pass. `currency_words` and `currency_words_en` name the currency, and every sentence that
prints the words takes its own currency name out. The guard measures the sentence, not the flag: a flag can be passed
correctly inside a sentence that names the currency, and that prints the name twice - the defect the review called
CERT-F. A call sitting inside a sentence that names a currency fails here, whatever the call itself looks like.
"""
import ast
import inspect
import pathlib
import re

from app.salary_certificate_text import words_from_amount
from app.salary_words import currency_words, currency_words_en

ROOT = pathlib.Path(__file__).resolve().parents[1]

CURRENCY_NAMES = ('جنيه', 'قرش', 'Egyptian Pound', 'Piastre', '埃及镑', '皮阿斯特')

CALLS = ('currency_words', 'currency_words_en')


def _calls(path):
    """Every call of the two functions in a file, with the source of the statement it sits in."""
    source = path.read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', '') in CALLS:
            yield node, source


def test_the_words_always_name_the_currency():
    assert 'unit' not in inspect.signature(currency_words).parameters, 'the flag that leaves the currency out is back'
    assert 'unit' not in inspect.signature(currency_words_en).parameters, 'the flag that leaves the currency out is back'
    assert currency_words(5002)[0] == 'خمسة آلاف وجنيهان لا غير'
    assert currency_words(1202)[0] == 'ألف ومائتان وجنيهان لا غير'
    assert currency_words_en(5002) == 'Five Thousand and Two Egyptian Pounds'
    assert words_from_amount('1202') == ('ألف ومائتان وجنيهان لا غير', '壹仟贰佰零贰埃及镑整'), (
        'the certificate field stopped printing the named words')


def test_no_module_passes_a_unit_flag():
    """A flag nobody needs is a flag somebody sets. The parameter is gone; a call that still passes it is dead code."""
    found = []
    for path in sorted((ROOT / 'app').rglob('*.py')):
        for node, _source in _calls(path):
            for keyword in node.keywords:
                if keyword.arg == 'unit':
                    found.append(f'{path.relative_to(ROOT).as_posix()}:{node.lineno}')
    assert not found, 'these calls still pass a unit flag to a function that has none: ' + repr(found)


def test_no_call_sits_in_a_sentence_that_names_the_currency():
    """The words carry the currency, so a sentence that names it beside them prints it twice.

    The salary certificate is the decided exception: a figure on a sheet handed to a bank names its currency, and there
    the words repeat it on purpose (15 Dec 2026). Every other caller takes the name out of its own sentence.
    """
    offenders = []
    for path in sorted((ROOT / 'app').rglob('*.py')):
        if path.name == 'salary_certificate_text.py':
            continue
        for node, source in _calls(path):
            # The line the call is written in, not the whole function: a function may print the words in one sentence
            # and the currency in another, and only the same sentence doubles it.
            lines = source.splitlines()
            line = lines[node.lineno - 1] if node.lineno - 1 < len(lines) else ''
            if any(name in line for name in CURRENCY_NAMES):
                offenders.append(f'{path.relative_to(ROOT).as_posix()}:{node.lineno}: {line.strip()[:120]}')
    assert not offenders, (
        'these calls print the currency twice - the words name it and so does the line around them: ' + repr(offenders))


def _logical_lines(source):
    """Statements, not physical lines: the English certificate sentence is written as two f-strings on two lines."""
    depth, current = 0, []
    for line in source.splitlines():
        current.append(line)
        depth += line.count('(') - line.count(')')
        if depth <= 0:
            yield '\n'.join(current)
            depth, current = 0, []
    if current:
        yield '\n'.join(current)


def test_the_certificate_sentences_name_the_currency_beside_the_figure():
    """All three certificate sentences name the currency beside the figure, and the words repeat it on purpose.

    A bare figure beside words that carry the currency reads as two different figures on a sheet a bank keeps
    (15 Dec 2026). The repetition is the point, so this guard asks for the name rather than refusing it.
    """
    source = (ROOT / 'app' / 'salary_certificate_text.py').read_text(encoding='utf-8')
    # Every statement that prints the figure. The English sentence is three f-strings on three lines, so the check is
    # per statement, and the name has to be in the same statement as the figure.
    sentences = [block.strip() for block in _logical_lines(source) if '{amount}' in block]
    assert len(sentences) == 3, f'expected the three certificate sentences, found {len(sentences)}: {sentences}'
    for sentence in sentences:
        assert any(name in sentence for name in CURRENCY_NAMES), (
            'the certificate prints a figure with no currency beside it: ' + sentence[:160])


def test_the_advance_form_and_the_receipt_print_only_the_same_way():
    """«Only …» in front of the words, everywhere: the receipt and the payslip printed it in front, the advance form
    printed it after the words (11 Dec 2026)."""
    form = (ROOT / 'app' / 'forms_advance.py').read_text(encoding='utf-8')
    assert re.search(r'"Only " \+ currency_words_en\(', form), 'the advance form stopped printing "Only" in front'
    assert "' only'" not in form, 'the advance form puts the "only" after the words again'
    payslip = (ROOT / 'app' / 'payslip.py').read_text(encoding='utf-8')
    assert '"Only " + currency_words_en(' in payslip
    assert "' only'" not in payslip
