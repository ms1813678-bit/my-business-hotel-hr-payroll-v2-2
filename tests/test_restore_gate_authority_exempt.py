"""A route that takes the exclusive credential lock inside its request must be exempt from the restore read gate.

The gate holds a shared advisory lock for the whole request. A handler that then asks for the exclusive lock waits on
its own request until the three-second lock timeout, so the save fails on a real server while every test passes
(P1, Main 10 Dec 2026: saving allowances answered a driver token instead of saving).

This test ties the two lists together instead of trusting a hand-kept one: it reads the routes that call `authority`
without `read_only=True` and requires each to be exempt.
"""
import ast
import re
from pathlib import Path

import pytest

from app.restore_lock import restore_gate_exempt

APP = Path(__file__).resolve().parents[1] / "app"


def _exclusive_lock_routes():
    """(method, path) for every handler that calls authority(...) with read_only not set to True."""
    found = []
    for path in APP.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "authority(" not in source and "save_allowances(" not in source:
            continue
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            # save_allowances is the service that calls authority, so a handler that calls it takes the same lock.
            calls_exclusive = any(
                isinstance(inner, ast.Call) and getattr(inner.func, "id", "") in {"authority", "save_allowances"}
                and not any(kw.arg == "read_only" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                            for kw in inner.keywords)
                for inner in ast.walk(node))
            if not calls_exclusive:
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call) or not getattr(decorator.func, "attr", "").startswith(
                        ("get", "post")):
                    continue
                method = decorator.func.attr.upper()
                if decorator.args and isinstance(decorator.args[0], ast.Constant):
                    found.append((method, decorator.args[0].value, f"{path.name}:{node.lineno}"))
    return found


def test_the_scan_finds_the_allowance_route():
    routes = {(method, path) for method, path, _ in _exclusive_lock_routes()}
    assert ("POST", "/payroll/items/{item_id}/allowances") in routes, sorted(routes)


@pytest.mark.parametrize("method,path,where", _exclusive_lock_routes())
def test_every_exclusive_lock_route_is_exempt_from_the_restore_gate(method, path, where):
    concrete = re.sub(r"\{[^}]+\}", "7", path)
    assert restore_gate_exempt(method, concrete), f"{where} takes the exclusive lock but the gate holds a shared one"
