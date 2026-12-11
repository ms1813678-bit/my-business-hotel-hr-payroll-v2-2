"""The error codes the application can actually put in a URL, and the templates that handle them.

Read with `ast` rather than with a pattern. A regex over the source misses the most common shape there is:
`f"/payroll/runs/{run_id}?error=absence_leave_conflict"` is one string literal with the code inside it, so a scan that
only accepts a whole quoted code reported 34 dead branches where there are 2 (11 Dec 2026). A guard built on that scan
is wrong in the direction that makes the work look cleaner than it is.

The send positions are deliberately few. A matcher that accepts any string that looks like a code matched 3439 strings
and would have passed while reading half the text. Only these count:

1. after `error=` inside a longer string, f-string parts included;
2. a value under the key `error` in a dict;
3. the value assigned to a name `code`;
4. the value assigned to a name `error`;
5. the first argument of a `render(...)` call.

`tests/test_error_code_guard.py` pins each of those and the ones that must NOT count, because a matcher widened later
must fail a test instead of quietly matching everything.
"""
from __future__ import annotations

import ast
import pathlib
import re

CODE = re.compile(r"^[a-z][a-z_]{2,40}$")
IN_URL = re.compile(r"[?&]error=([a-z_]+)")
IN_LIST = re.compile(r"error\s+in\s+[\(\[]([^\)\]]*)[\)\]]")
QUOTED = re.compile(r"[\"']([a-z_]+)[\"']")
RENDERERS = {'render'}
CODE_NAMES = {'code', 'error'}
URL_NAME = re.compile(r"[?&]error=\{([a-z_][a-z0-9_]*)\}")


def _constants(node: ast.AST | None) -> list[str]:
    """Every string constant under this node, f-string parts included."""
    if node is None:
        return []
    return [child.value for child in ast.walk(node)
            if isinstance(child, ast.Constant) and isinstance(child.value, str)]


def _code_like(texts: list[str]) -> set[str]:
    return {text for text in texts if CODE.match(text)}


def codes_in_tree(tree: ast.AST) -> set[str]:
    """The codes this module can send, from the positions that are actually a send."""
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
        # 3 and 4. code = "overtime_hours", error = "name"
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in CODE_NAMES:
                    found |= _code_like(_constants(node.value))
        # 6. getattr(exc, "code", "request"): the default is the code the route falls back to, so it is a code the
        #    application can send. Missing it made `request` and `reject` look dead while two routes were sending them.
        if isinstance(node, ast.Call) and len(node.args) >= 3:
            func = node.func
            called = getattr(func, 'id', None) or getattr(func, 'attr', None)
            if called == 'getattr':
                last = node.args[2]
                if isinstance(last, ast.Constant) and isinstance(last.value, str) and CODE.match(last.value):
                    found.add(last.value)
        # 5. render("wrong_current", status_code=400)
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            name = getattr(func, 'id', None) or getattr(func, 'attr', None)
            if name in RENDERERS:
                found |= _code_like(_constants(node.args[0]))
    # 6. a name interpolated into ?error={name}: the codes assigned to that name in the same function are sent.
    #    The payroll create route builds its code in a chain of conditional expressions and interpolates the variable,
    #    so without this the five create_* codes looked dead while the route was sending them.
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        names = set()
        for child in ast.walk(func):
            if not isinstance(child, ast.JoinedStr):
                continue
            for part in child.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    names |= set(URL_NAME.findall(part.value))
            # In f"/payroll?error={reason}" the "error=" is a constant part and {reason} is a formatted value beside
            # it, so the name is read from the formatted values of the same f-string.
            constants = [part.value for part in child.values
                         if isinstance(part, ast.Constant) and isinstance(part.value, str)]
            if any('error=' in text for text in constants):
                for part in child.values:
                    if isinstance(part, ast.FormattedValue) and isinstance(part.value, ast.Name):
                        names.add(part.value.id)
        if not names:
            continue
        for child in ast.walk(func):
            if isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Name) and target.id in names:
                        found |= _code_like(_constants(child.value))
    return found


# Declared sources: places that produce a code without it appearing in a send position above. Each entry names the
# mechanism, the file and the symbol, and `external_codes` verifies it by finding the symbol and at least one code in
# it. An entry that finds nothing is a failure, not a quiet zero: the list is part of the guard, not a back door.
EXTERNAL_SOURCES = (
    ('AdvanceError("code", ...)', 'app/advance_workflow.py', 'AdvanceError'),
    # The month refusals name their code at the raise, so the payroll route sends `{code}` and no URL literal carries
    # it. Without this entry the four create codes read as dead branches on payroll.html (11 Dec 2026).
    ('PayrollCreateError("code", ...)', 'app/payroll_workflow.py', 'PayrollCreateError'),
    ('AllowanceError("code", ...)', 'app/payroll_allowances.py', 'AllowanceError'),
    ('LeaveDraftError("code", ...)', 'app/leave_workflow.py', 'LeaveDraftError'),
    ('STAFF_ACTION_CREATE_FIELDS values', 'app/main.py', 'STAFF_ACTION_CREATE_FIELDS'),
    ('_attendance_adjustment_error returns', 'app/main.py', '_attendance_adjustment_error'),
)


def _codes_in_symbol(source_file: pathlib.Path, name: str) -> set[str]:
    """Codes a declared mechanism can produce: a called exception class, a dict of codes, or a function's returns."""
    tree = ast.parse(source_file.read_text(encoding='utf-8'))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            called = getattr(func, 'id', None) or getattr(func, 'attr', None)
            if called == name and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str) and CODE.match(first.value):
                    found.add(first.value)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name and isinstance(node.value, ast.Dict):
                    for item in list(node.value.keys) + list(node.value.values):
                        if isinstance(item, ast.Constant) and isinstance(item.value, str) and CODE.match(item.value):
                            found.add(item.value)
        if isinstance(node, ast.FunctionDef) and node.name == name:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Constant):
                    value = sub.value.value
                    if isinstance(value, str) and CODE.match(value):
                        found.add(value)
                if isinstance(sub, ast.Assign):
                    for target in sub.targets:
                        if isinstance(target, ast.Name) and isinstance(sub.value, ast.Constant):
                            value = sub.value.value
                            if isinstance(value, str) and CODE.match(value):
                                found.add(value)
    return found


def external_codes(root: pathlib.Path) -> dict[str, set[str]]:
    """The codes each declared source produces, keyed by its label. Raises on a source that proves nothing."""
    root = pathlib.Path(root)
    out: dict[str, set[str]] = {}
    for label, relative, symbol in EXTERNAL_SOURCES:
        path = root / relative
        if not path.exists():
            raise AssertionError(f'declared source file is gone: {label} ({relative})')
        codes = _codes_in_symbol(path, symbol)
        if not codes:
            raise AssertionError(f'declared source produces nothing, so the entry is unproved: {symbol} in {relative}')
        out[label] = codes
    return out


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
    """The error codes each template has a branch for, from both shapes a branch takes.

    `{% elif error == "item" %}` and `{% elif error in ('approve_cap', 'paid_cap') %}` are the same thing to the page.
    Reading only the first undercounted the tree by 25 branches, all of them in advances.html (11 Dec 2026).
    """
    handled: dict[str, set[str]] = {}
    for path in sorted(pathlib.Path(templates).glob('*.html')):
        source = path.read_text(encoding='utf-8')
        codes = set(re.findall(r'error\s*==\s*["\']([a-z_]+)["\']', source))
        for group in IN_LIST.findall(source):
            codes |= set(QUOTED.findall(group))
        if codes:
            handled[path.name] = codes
    return handled


def template_renderers(root: pathlib.Path) -> dict[str, set[pathlib.Path]]:
    """Which module renders each template.

    Two shapes: `TemplateResponse(name="x.html", ...)`, and a local wrapper that takes the template as its second
    positional argument - `_render(request, "x.html", ...)` in app/sync_device_pair_routes.py. Missing the wrapper made
    a live template look unreachable and its codes look dead.
    """
    renderers: dict[str, set[pathlib.Path]] = {}
    for path in sorted(pathlib.Path(root).rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            names = set()
            for keyword in node.keywords:
                if keyword.arg == 'name':
                    names |= {text for text in _constants(keyword.value) if text.endswith('.html')}
            if len(node.args) >= 2:
                second = node.args[1]
                if isinstance(second, ast.Constant) and isinstance(second.value, str) and second.value.endswith('.html'):
                    names.add(second.value)
            for name in names:
                renderers.setdefault(name, set()).add(path)
    return renderers


def all_sent(root: pathlib.Path) -> set[str]:
    """Every code the application can send: the modelled positions, the declared sources and the refusal table."""
    from app.open_day_refusal import BLOCKED_REFUSAL_CODE, RESOLVE_REFUSAL_CODES
    from app.refusal_messages import SENTENCES
    from app.restore_refusal import RESTORE_REFUSAL_CODES

    base = pathlib.Path(root)
    sent = codes_sent(base / 'app') if (base / 'app').exists() else codes_sent(base)
    for codes in external_codes(base).values():
        sent |= codes
    # The open-day refusal table holds the rule's own words on the left and the page code on the right; the route
    # redirects with exactly that code, so its values are codes the app sends.
    # The restore refusal table is the same shape: the reason's own words on the left, the page code on the right.
    return (sent | set(SENTENCES) | set(RESOLVE_REFUSAL_CODES.values()) | {BLOCKED_REFUSAL_CODE}
            | set(RESTORE_REFUSAL_CODES.values()))


if __name__ == '__main__':
    import sys

    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from app.refusal_messages import SENTENCES

    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.')
    handled = codes_handled(root / 'app/templates')
    sent = codes_sent(root / 'app')
    renderers = template_renderers(root / 'app')
    all_handled = set().union(*handled.values()) if handled else set()
    print('templates with branches:', len(handled))
    print('branch codes:', sum(len(codes) for codes in handled.values()), '| distinct:', len(all_handled))
    print('codes the app can send:', len(sent), '| refusal table:', len(SENTENCES))
    print('templates with a render site:', len(renderers))
    missing_site = sorted(name for name in handled if name not in renderers)
    print('templates with no render site:', missing_site)
    orphans = sorted(code for code in all_handled if code not in sent and code not in SENTENCES)
    print('orphans against the whole app:', len(orphans))
    for code in orphans:
        print('  ', code, '->', ', '.join(name for name, codes in handled.items() if code in codes))
