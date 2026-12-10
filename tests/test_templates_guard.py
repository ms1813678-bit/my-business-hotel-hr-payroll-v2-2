"""Guard on the templates themselves, not on the pages that happen to be tested.

A regex rewrite across 90+ templates can leave a literal `{{ '{{` artifact or truncate a filter name, and only the
pages a test happens to open would go red. These checks read every template in app/templates.
"""
import re
from pathlib import Path


TEMPLATES = sorted(Path(__file__).resolve().parents[1].joinpath("app", "templates").glob("*.html"))
# Only expressions are scanned: CSS and text inside the markup also carry "|".
EXPRESSION = re.compile(r"\{\{(.*?)\}\}", re.S)
FILTER_USE = re.compile(r"\|\s*([a-zA-Z_][a-zA-Z0-9_]*)")
# Sizes, not money: the only amounts allowed to format outside fmt_money.
NOT_MONEY = {("backup.html", 158)}
# The two filters are told apart by name, not by a list of line numbers: `fmt_money` prints an amount and
# `fmt_month` prints a stored month. Anything else spelled fmt_m* is a truncation of one of them - the old
# allowlist named a line per position and had already drifted one line off `payroll_run.html`, so a real
# truncation could have sat in the gap (full run of 10 Dec 2026).
MONEY_AND_MONTH_FILTERS = {"fmt_money", "fmt_month"}


def test_every_template_compiles():
    from app.main import templates
    broken = []
    for path in TEMPLATES:
        try:
            templates.env.get_template(path.name)
        except Exception as error:  # noqa: BLE001 - the point is to name every broken file, not the first
            broken.append(f"{path.name}: {error}")
    assert broken == [], "\n".join(broken)


def test_no_regex_rewrite_artifacts():
    artifacts = []
    for path in TEMPLATES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "{{ '{{" in line or '{{ "{{' in line or "{{ '{%" in line:
                artifacts.append(f"{path.name}:{number}")
    assert artifacts == [], f"leftover brace artifacts: {artifacts}"


def test_every_filter_used_is_registered():
    from app.main import templates
    known = set(templates.env.filters)
    unknown = []
    for path in TEMPLATES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for name in FILTER_USE.findall(" ".join(EXPRESSION.findall(line))):
                if name not in known:
                    unknown.append(f"{path.name}:{number} |{name}")
    assert unknown == [], f"filters a page uses but nothing registers: {unknown}"


def test_money_filter_is_never_truncated_to_the_month_filter():
    stray = []
    for path in TEMPLATES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in re.finditer(r"\|\s*(fmt_m[a-zA-Z0-9_]*)", line):
                if match.group(1) not in MONEY_AND_MONTH_FILTERS:
                    stray.append(f"{path.name}:{number} uses |{match.group(1)}")
    assert stray == [], "a truncated money or month filter: " + "; ".join(stray)


def test_no_amount_formatted_outside_fmt_money():
    offenders = []
    for path in TEMPLATES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if '"%.2f"|format' in line and (path.name, number) not in NOT_MONEY:
                offenders.append(f"{path.name}:{number}")
    assert offenders == [], "%.2f formatting still used on a screen: " + str(offenders)


def test_no_amount_goes_through_float():
    offenders = []
    for path in TEMPLATES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for expression in EXPRESSION.findall(line):
                if "fmt_money" in expression and "|float" in expression:
                    offenders.append(f"{path.name}:{number}")
    assert offenders == [], f"a money figure converted to float before fmt_money: {offenders}"


# A month filter prints a stored month. The field it reads has to be named as one: the filter refuses a money figure at
# render time, on a 500 page, and that is protection at the wrong end of the run. `item.net_pay|fmt_month` injected into
# a copy of the tree went through this file without a word before this rule existed (Main, 10 Dec 2026). The rule reads
# the name on the left of the pipe, which is the only type information a template carries.
MONTH_FILTERS = ("fmt_month", "month_label")
MONTH_FIELD = re.compile(r"\b[a-z_]*(?:month|period)[a-z_]*\b")


def test_a_month_filter_only_reads_a_field_named_as_a_month():
    offenders = []
    for path in TEMPLATES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for expression in EXPRESSION.findall(line):
                for match in re.finditer(r"([^|{}]+?)\|\s*(fmt_month|month_label)\b", expression):
                    source = match.group(1).strip().strip("()").strip()
                    if not MONTH_FIELD.search(source):
                        offenders.append(f"{path.name}:{number} |{match.group(2)} on {source!r}")
    assert offenders == [], "a month filter on a field that is not named as a month: " + "; ".join(offenders)
