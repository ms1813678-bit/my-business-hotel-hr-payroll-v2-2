"""A call placed above a function's docstring turns the docstring into a dead string and `__doc__` into None.

`note_document_start()` was inserted above `build_document`'s docstring in `app/reports.py` on 15 Dec 2026, which cost
the documentation of the one function every PDF goes through while the whole suite stayed green: the string still
parsed, it just stopped being a docstring. This reads the tree with `ast` and refuses a string statement that is not
the first statement of its function, which is exactly that mistake.
"""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"


def _dead_strings(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for index, statement in enumerate(node.body):
            if index == 0:
                continue
            value = getattr(statement, "value", None)
            if isinstance(statement, ast.Expr) and isinstance(value, ast.Constant) and isinstance(value.value, str):
                yield f"{path.relative_to(APP.parent)}:{statement.lineno} in {node.name}"


def test_no_function_carries_a_dead_docstring():
    offenders = [found for path in sorted(APP.rglob("*.py")) for found in _dead_strings(path)]
    assert not offenders, offenders


def test_the_documents_every_print_goes_through_keep_their_docstrings():
    from app.form_layout import render_form
    from app.payslip import build_payslip_pdf
    from app.reports import build_document

    for function in (build_document, build_payslip_pdf, render_form):
        assert function.__doc__, function.__module__ + "." + function.__name__
