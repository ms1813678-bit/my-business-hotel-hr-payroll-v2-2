"""A module that formats money must have its `money` import at module level.

main.py:3159 and :3172 called money() with the import buried inside another function, and 18 tests went red with
NameError only because those pages happened to be covered. This reads the source instead of the pages.

A name `money` bound locally (a variable, a parameter, or a nested def called money) is not the payroll helper and is
not flagged - payslip.py keeps an Excel number format in one and reports.py defines its own nested money().
"""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1].joinpath("app")


def _imports_money(node):
    return isinstance(node, ast.ImportFrom) and node.module == "app.payroll_math" and any(
        alias.name == "money" for alias in node.names)


def _binds_money(node):
    if isinstance(node, ast.arg) and node.arg == "money":
        return True
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "money":
        return True
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "money" for t in node.targets):
        return True
    if isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.For)):
        target = getattr(node, "target", None)
        return isinstance(target, ast.Name) and target.id == "money"
    return False


def _walk_functions(node, bound_above=False):
    """Yield (function, uses_money, bound) for every function, carrying whether money is bound in an outer scope."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # A nested def called money, a parameter or a local variable all bind the name in this scope.
            binds_here = _binds_money(child) or any(_binds_money(inner) for inner in ast.walk(child) if inner is not child)
            uses = any(isinstance(inner, ast.Name) and inner.id == "money" and isinstance(inner.ctx, ast.Load)
                       for inner in ast.walk(child))
            imported = any(_imports_money(inner) for inner in ast.walk(child))
            yield child, uses, (bound_above or binds_here or imported)
            yield from _walk_functions(child, bound_above or binds_here or imported)
        else:
            yield from _walk_functions(child, bound_above)


def test_every_module_using_money_imports_it_at_module_level():
    offenders = []
    for path in sorted(APP.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(_imports_money(node) for node in tree.body):
            continue
        module_binds = any(_binds_money(node) for node in tree.body)
        for function, uses, covered in _walk_functions(tree, module_binds):
            if uses and not covered:
                offenders.append(f"{path.name}:{function.lineno} {function.name}() uses money with no module-level import")
    assert offenders == [], "\n".join(offenders)
