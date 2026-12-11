"""A screen that can receive an error code it has no sentence for says the neutral line, never a wrong one.

Two screens answered every unknown code with "the record was not found" (`advances.html`, `staff_actions.html`): an
employee whose database call failed was told the record did not exist. The neutral line lives in one place now,
app/templates/_neutral_error.html, and a screen either includes it or ends its chain with a catch-all of its own.

The set under test is the union of two sources, because a template nobody remembered receives a code just as well as
one that branches on it:
  - the templates scripts/error_codes_ast.codes_handled finds a branch in,
  - the templates scripts/error_codes_ast.template_renderers proves a route renders.
Both counts are printed. A template in either set that can print nothing for an unknown code fails by name.

Mutation: delete the include line from app/templates/advances.html and this file fails naming it.
"""
import pathlib
import re

from scripts.error_codes_ast import codes_handled, template_renderers

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app" / "templates"
PARTIAL = "_neutral_error.html"
INCLUDE = '{% include "_neutral_error.html" %}'
# A catch-all is a branch that runs when no specific code matched, or a final `elif error` that prints its own words.
CATCH_ALL = re.compile(r"\{%\s*(else|elif error)\s*%\}")


def _templates_under_test() -> tuple[set[str], int, int]:
    branching = set(codes_handled(TEMPLATES))
    rendered = {path.name for paths in template_renderers(ROOT).values() for path in paths}
    return branching | rendered, len(branching), len(rendered)


ARABIC_WORDS = re.compile(r"[\u0600-\u06FF][\u0600-\u06FF\s،.:؛]{8,}")


BRANCH = re.compile(r"error\s*(==|in)\s*['\"(]")


def _has_neutral_answer(source: str) -> bool:
    """The include, or a catch-all after the last real branch that prints a sentence.

    A catch-all that prints nothing - a placeholder, an empty branch - is the state this test exists to catch, so the
    branch body has to carry words: the first version accepted any `{% else %}` and a mutation that replaced the
    include with an empty `{% else %}` still passed. The region starts at the last real branch, not at the last time
    the word "error" appears: `error_text` is a value, not a branch, and reading it as one put payroll_run's catch-all
    outside the region.
    """
    if INCLUDE in source:
        return True
    # Every chain in the file is examined, not only the last one: payroll.html branches on `create_threeway` again
    # further down, and anchoring on the last branch read the wrong block and rejected a screen that answers.
    for branch in BRANCH.finditer(source):
        segment = source[branch.end():]
        close = segment.find("{% endif %}")
        if close == -1:
            continue
        region = segment[:close]
        catch_all = CATCH_ALL.search(region)
        if catch_all is not None and ARABIC_WORDS.search(region[catch_all.end():]):
            return True
    return False


def test_every_screen_that_can_print_an_error_code_answers_an_unknown_one():
    under_test, branching_count, rendered_count = _templates_under_test()
    inspected = includes = catch_alls = 0
    missing = []
    for name in sorted(under_test):
        path = TEMPLATES / name
        if not path.exists():
            continue
        source = path.read_text(encoding="utf-8")
        if not re.search(r"error\s*(==|in)", source):
            continue                      # rendered, but no error branch: it cannot print a code
        inspected += 1
        if INCLUDE in source:
            includes += 1
        elif _has_neutral_answer(source):
            catch_alls += 1
        else:
            missing.append(name)
    print(f"templates inspected: {inspected} (branching {branching_count}, rendered {rendered_count})")
    print(f"neutral partial included: {includes}; own catch-all: {catch_alls}; rejected: {len(missing)}")
    assert inspected, "the scan found no template with an error branch, so it proves nothing"
    assert not missing, (
        "these screens can print an error code and print nothing when they do not know it: " + ", ".join(missing))


def test_the_partial_carries_the_catalog_sentence_and_no_second_wording():
    from app.refusal_messages import GENERIC_SENTENCE

    source = (TEMPLATES / PARTIAL).read_text(encoding="utf-8")
    assert GENERIC_SENTENCE in source, "the partial must carry the catalogue sentence, not a new one"
    assert "مسؤول التشغيل" in source
