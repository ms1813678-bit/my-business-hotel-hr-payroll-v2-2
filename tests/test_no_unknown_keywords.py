"""No call may pass a keyword the function it names does not take.

On 11 Dec 2026 the currency flag came off `currency_words` and five lines in
tests/test_arabic_amount_words_ending_in_one.py kept passing `unit=`. The local gate ran the files it was told to run
and stayed green; CI went red with 26 TypeErrors. Removing a parameter is not finished until every call site in the
tree agrees, so this walks app/ and tests/ and checks each keyword against the signature of the function the call
actually reaches: the one defined in the same file, or the one imported from a module in this tree. A call through an
attribute (`module.func(...)`, `self.func(...)`) belongs to that object and is not judged here, and a name defined with
**kwargs accepts anything.
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _module_name(path):
    relative = path.relative_to(ROOT).with_suffix('')
    parts = list(relative.parts)
    if parts[-1] == '__init__':
        parts.pop()
    return '.'.join(parts)


def _tree():
    """module name -> path, for every module in app/ and tests/."""
    modules = {}
    for top in ('app', 'tests'):
        for path in sorted((ROOT / top).rglob('*.py')):
            modules[_module_name(path)] = path
    return modules


def _definitions(tree):
    """(module, function name) -> list of (accepted keyword names, takes **kwargs)."""
    found = {}
    for module, path in tree.items():
        body = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(body):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            arguments = node.args
            names = {arg.arg for arg in list(arguments.posonlyargs) + list(arguments.args) + list(arguments.kwonlyargs)}
            names -= {'self', 'cls'}
            found.setdefault((module, node.name), []).append((names, arguments.kwarg is not None))
    return found


def _imports(body):
    """Local name -> the module it was imported from."""
    bound = {}
    for node in ast.walk(body):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                bound[alias.asname or alias.name] = node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound[alias.asname or alias.name.split('.')[0]] = alias.name
    return bound


def _raises_type_error(node):
    """`pytest.raises(TypeError, ...)`: the call beside it is supposed to be refused."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'raises'
        and bool(node.args)
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == 'TypeError'
    )


def _calls_inside(body):
    """Yield (call, inside a `raises(TypeError)` block), because a refused keyword there is the point of the test."""
    def visit(node, guarded):
        for child in ast.iter_child_nodes(node):
            child_guarded = guarded or isinstance(child, (ast.With, ast.AsyncWith)) and any(
                _raises_type_error(item.context_expr) for item in child.items)
            child_guarded = child_guarded or _raises_type_error(node)
            if isinstance(child, ast.Call):
                yield child, child_guarded
            yield from visit(child, child_guarded)
    yield from visit(body, False)


def _shadowed(body):
    """Names a file binds to something other than a module-level import: parameters, locals, nested functions.

    A test that takes a fixture called `call`, or a nested `def pair(...)`, is not calling the module-level function of
    that name, so the scan must not judge it by that function's signature.
    """
    names = set()
    for node in ast.walk(body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            arguments = node.args
            for arg in list(arguments.posonlyargs) + list(arguments.args) + list(arguments.kwonlyargs):
                names.add(arg.arg)
            if arguments.vararg:
                names.add(arguments.vararg.arg)
            if arguments.kwarg:
                names.add(arguments.kwarg.arg)
            if node.name not in {'test_' + node.name}:      # the definition itself binds the name in its scope
                names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, (ast.ExceptHandler,)) and node.name:
            names.add(node.name)
    return names


def _accepted_variants(module, name, definitions):
    """What the call reaches, or None when this tree does not define it."""
    exact = definitions.get((module, name))
    if exact:
        return exact
    # Imported from elsewhere in the tree, or re-exported: every definition of that name in the tree applies.
    return None


def test_no_call_passes_a_keyword_its_function_does_not_take():
    tree = _tree()
    definitions = _definitions(tree)
    names_in_tree = {}
    for module, name in definitions:
        names_in_tree.setdefault(name, []).extend(definitions[(module, name)])

    bad = []
    checked = 0
    for module, path in tree.items():
        body = ast.parse(path.read_text(encoding='utf-8'))
        bound = _imports(body)
        shadowed = _shadowed(body)
        for node, refused_on_purpose in _calls_inside(body):
            if not isinstance(node.func, ast.Name) or refused_on_purpose:
                continue
            name = node.func.id
            if name in bound:
                source = bound[name]
                if source not in tree:
                    continue                     # a standard-library or third-party function: not this tree's business
                variants = _accepted_variants(source, name, definitions) or names_in_tree.get(name)
            elif name in shadowed:
                continue                         # a fixture, a local, a nested function: not the module-level one
            else:
                variants = _accepted_variants(module, name, definitions)
            if not variants:
                continue
            checked += 1
            for keyword in node.keywords:
                if keyword.arg is None:          # **mapping: the keys are not in the source
                    continue
                if any(keyword.arg in accepted or takes_anything for accepted, takes_anything in variants):
                    continue
                bad.append(f'{path.relative_to(ROOT)}:{node.lineno} {name}({keyword.arg}=...)')
    assert checked > 100, f'the scan resolved only {checked} calls, so it proves little'
    assert not bad, 'a keyword the function does not take:\n' + '\n'.join(bad)
