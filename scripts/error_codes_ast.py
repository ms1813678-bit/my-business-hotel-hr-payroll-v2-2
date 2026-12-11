"""The error codes the application can actually put in a URL, read with `ast` rather than with a pattern.

A regex over the source misses the most common shape there is: `f"/payroll/runs/{run_id}?error=absence_leave_conflict"`
is one string literal with the code inside it, so a scan that only accepts a whole quoted code reported 34 dead
branches where there are 2 (11 Dec 2026). A guard built on that scan is wrong in the direction that makes the work look
cleaner than it is.

The first version of this module accepted any string that looked like a code, which made it match 3439 strings and
therefore almost never refuse. Only four places are an error code being sent:

1. after `error=` inside a longer string, f-string parts included;
2. a value under the key `error` in a dict;
3. the value assigned to a name `code`;
4. the first argument of a `render(...)` call.

`tests/test_error_code_guard.py` pins each of those and three that must NOT count, because a matcher widened later
must fail a test instead of quietly matching everything.
"""
from __future__ import annotations

import ast
import pathlib
import re

CODE = re.compile(r"^[a-z][a-z_]{2,40}$")
IN_URL = re.compile(r"[?&]error=([a-z_]+)")
RENDERERS = {'render'}


def _constants(node: ast.AST | None) -> list[str]:
    """Every string constant under this node, f-string parts included."""
    if node is None:
        return []
    return [child.value for child in ast.walk(node)
            if isinstance(child, ast.Constant) and isinstance(child.value, str)]


def _code_like(texts: list[str]) -> set[str]:
    return {text for text in texts if CODE.match(text)}


def codes_in_tree(tree: ast.AST) -> set[str]:
    """The codes this module can send, from the four positions that are actually a send."""
    found: set[str] = set()
    for node in ast.walk(tree):
        # 1. inside a URL string: f"?error=deduction" and f"?error={'deduction'}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found |= set(IN_URL.findall(node.value))
        if isinstance(node, ast.JoinedStr):
            # The code is often a formatted value of the same f-string: f"?error={'paid_blocked'}". The constant parts
            # carry the "error=" and the code sits beside them, so the whole node is read once.
            parts = [child.value for child in ast.walk(node)
                     if isinstance(child, ast.Constant) and isinstance(child.value, str)]
            if any('error=' in part for part in parts):
                found |= _code_like(parts)
        # 2. {"error": "code"} and {"error": code_value}
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == 'error':
                    found |= _code_like(_constants(value))
        # 3. code = "overtime_hours"
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == 'code':
                    found |= _code_like(_constants(node.value))
        # 4. render("wrong_current", status_code=400)
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            name = getattr(func, 'id', None) or getattr(func, 'attr', None)
            if name in RENDERERS:
                found |= _code_like(_constants(node.args[0]))
    return found


def codes_in_source(source: str) -> set[str]:
    """The same, for one piece of source: what the matcher test drives its table through."""
    return codes_in_tree(ast.parse(source))


def codes_sent(root: pathlib.Path) -> set[str]:
    """Every code app/ can send."""
    found: set[str] = set()
    for path in sorted(pathlib.Path(root).rglob('*.py')):
        found |= codes_in_source(path.read_text(encoding='utf-8'))
    return found


def codes_handled(templates: pathlib.Path) -> dict[str, set[str]]:
    """The error codes each template has a branch for."""
    handled: dict[str, set[str]] = {}
    for path in sorted(pathlib.Path(templates).glob('*.html')):
        source = path.read_text(encoding='utf-8')
        codes = set(re.findall(r'error\s*==\s*["\']([a-z_]+)["\']', source))
        if codes:
            handled[path.name] = codes
    return handled


if __name__ == '__main__':
    import sys

    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.')
    handled = codes_handled(root / 'app/templates')
    sent = codes_sent(root / 'app')
    all_handled = set().union(*handled.values()) if handled else set()
    orphans = sorted(code for code in all_handled if code not in sent)
    print('templates with branches:', len(handled))
    print('codes handled:', len(all_handled))
    print('codes the app can send:', len(sent))
    print('orphans:', len(orphans))
    for code in orphans:
        print('  ', code, '->', ', '.join(name for name, codes in handled.items() if code in codes))
