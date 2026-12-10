#!/usr/bin/env python3
"""Reverse call-graph audit: every route that can reach take_exclusive_credential_gate
must carry the takes_exclusive_credential_gate decorator.

Usage
    python gate_audit.py [REPO_ROOT] [--assert] [--quiet]

    REPO_ROOT  repository root (default: current directory)
    --assert   exit 1 when any gate-reaching route is undeclared (use in CI)
    --quiet    print only the summary line

Why this exists
    A forward sweep (start at the route, follow calls down) misses two things that
    this audit handles:

    1. Functions referenced as arguments, e.g.
           bounded_workbook_operation(leave_write_guard)
       A reference is not a Call node, so a call-only walk never follows it.
    2. Helpers nested inside a router factory, e.g. `source()` and `identity()`
       defined in the body of `monthly_earning_router()`. They are siblings of the
       handlers, not children, so a handler-only walk never reaches them. Resolving
       a bare name must walk the enclosing-scope chain outward, and functions must
       be keyed by their dotted scope path, not by (module, name), or same-named
       nested helpers in different modules collide.

    So: index every function as its own node, resolve bare names outward through the
    scope chain, treat function references inside call arguments as edges, and then
    walk UP from the gate (reverse reachability). A route is undeclared when it
    reaches the gate but no decorator in its list is the gate decorator.

Exit codes
    0  every gate-reaching route is declared (or --assert not given)
    1  at least one undeclared route, or the audit found no gate-reaching routes at all
    2  bad usage / repo root does not contain app/
"""
import ast
import pathlib
import sys
from collections import defaultdict, deque

GATE = ("app.restore_lock", "take_exclusive_credential_gate")
DECORATOR = "takes_exclusive_credential_gate"
ROUTE_DECORATORS = {"post", "put", "delete", "patch"}


def is_decl(dec):
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Name):
        return target.id == DECORATOR
    if isinstance(target, ast.Attribute):
        return target.attr == DECORATOR
    return False


def audit(root):
    files = sorted(root.glob("app/**/*.py"))
    if not files:
        raise SystemExit(f"no python files under {root}/app")

    def modname(p):
        parts = list(p.relative_to(root).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)

    nodes, parent, kids = {}, {}, defaultdict(list)
    path_of, imports, import_mods, routes = {}, {}, {}, {}

    def visit(node, prefix, path, mod, par):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                key = (mod, prefix + ch.name)
                nodes[key] = ch
                parent[key] = par
                path_of[key] = path
                kids[par].append(key)
                decs = ch.decorator_list
                for d in decs:
                    if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                            and d.func.attr in ROUTE_DECORATORS):
                        arg = ""
                        if d.args:
                            try:
                                arg = ast.literal_eval(d.args[0])
                            except Exception:
                                arg = ast.unparse(d.args[0])
                        routes[key] = dict(
                            method=d.func.attr.upper(),
                            route=arg,
                            line=ch.lineno,
                            path=path,
                            declared=any(is_decl(x) for x in decs),
                        )
                visit(ch, prefix + ch.name + ".", path, mod, key)
            else:
                visit(ch, prefix, path, mod, par)

    for p in files:
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        mod = modname(p)
        imp, impm = {}, {}
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module:
                for a in n.names:
                    imp[a.asname or a.name] = (n.module, a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.asname:
                        impm[a.asname] = a.name
                    else:
                        impm[a.name.split(".")[0]] = a.name.split(".")[0]
        imports[mod] = imp
        import_mods[mod] = impm
        visit(tree, "", p, mod, None)

    def lookup(mod, fkey, name):
        """Resolve a bare name: enclosing scopes outward, then module level, then imports."""
        cur = fkey
        while cur is not None:
            for ck in kids.get(cur, []):
                if ck[1].split(".")[-1] == name:
                    return ck
            cur = parent[cur]
        for ck in kids.get(None, []):
            if ck[0] == mod and ck[1].split(".")[-1] == name:
                return ck
        if name in imports[mod]:
            return imports[mod][name]
        return None

    def targets(call, mod, fkey):
        out = set()
        f = call.func
        cands = []
        if isinstance(f, ast.Name):
            cands.append(f.id)
        elif isinstance(f, ast.Attribute):
            b = f.value
            if isinstance(b, ast.Name) and b.id in import_mods[mod]:
                out.add((import_mods[mod][b.id], f.attr))
            elif isinstance(b, ast.Name) and b.id in imports[mod]:
                m, nm = imports[mod][b.id]
                out.add((m, nm + "." + f.attr))
        # function REFERENCES passed as arguments are edges too
        for a in list(call.args) + [k.value for k in call.keywords]:
            if isinstance(a, ast.Name):
                cands.append(a.id)
            elif isinstance(a, ast.Attribute):
                b = a.value
                if isinstance(b, ast.Name) and b.id in imports[mod]:
                    m, nm = imports[mod][b.id]
                    out.add((m, nm + "." + a.attr))
        for nm in cands:
            r = lookup(mod, fkey, nm)
            if r:
                out.add(r)
        return out

    edges = {k: set() for k in nodes}
    for k, node in nodes.items():
        mod = k[0]
        for c in ast.walk(node):
            if isinstance(c, ast.Call):
                edges[k] |= targets(c, mod, k)

    reach, changed = set(), True
    while changed:
        changed = False
        for k, ts in edges.items():
            if k in reach:
                continue
            if GATE in ts or (ts & reach):
                reach.add(k)
                changed = True

    def chain(key):
        """Shortest path key -> ... -> GATE, so the report can name the first hop."""
        if key == GATE:
            return [key]
        prev = {key: None}
        q = deque([key])
        while q:
            k = q.popleft()
            for t in edges.get(k, ()):
                if t == GATE:
                    c = [t, k]
                    while prev[c[-1]] is not None:
                        c.append(prev[c[-1]])
                    return list(reversed(c))
                if t in nodes and t not in prev:
                    prev[t] = k
                    q.append(t)
        return []

    hit = [(k, r) for k, r in routes.items() if k in reach]
    rows = []
    for k, r in hit:
        ch = chain(k)
        hop = ch[1][1].split(".")[-1] if len(ch) > 1 else "direct"
        rows.append(dict(method=r["method"], route=r["route"], path=str(r["path"]),
                         line=r["line"], declared=r["declared"], via=hop))
    rows.sort(key=lambda x: (not x["declared"], x["path"], x["line"]))
    return rows


def main(argv):
    root = pathlib.Path(".")
    do_assert = False
    quiet = False
    for a in argv:
        if a == "--assert":
            do_assert = True
        elif a == "--quiet":
            quiet = True
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        else:
            root = pathlib.Path(a)
    if not (root / "app").is_dir():
        print(f"error: {root}/app not found", file=sys.stderr)
        return 2

    rows = audit(root)
    undeclared = [r for r in rows if not r["declared"]]
    print(f"gate-reaching routes: {len(rows)} | declared: {len(rows) - len(undeclared)}"
          f" | UNDECLARED: {len(undeclared)}")
    if not quiet:
        print("\n=== ROUTES THAT REACH take_exclusive_credential_gate ===")
        for r in rows:
            mark = "DECLARED  " if r["declared"] else "*** UNDECLARED ***"
            print(f"{mark} {r['method']:5} {r['route']:70} {r['path']}:{r['line']}  via={r['via']}")
        if undeclared:
            print("\n=== UNDECLARED ONLY ===")
            for r in undeclared:
                print(f"{r['method']} {r['route']}  ({r['path']}:{r['line']}, via {r['via']})")
    if not rows:
        print("error: no route reaches the gate - the index is broken, not the code", file=sys.stderr)
        return 1
    if do_assert and undeclared:
        print(f"\nFAIL: {len(undeclared)} route(s) reach the credential gate without the decorator",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
