"""Leave screens: the role that can open a screen can save on it.

Mo's rule (approved 3 Dec 2026 22:58:13, relayed by Main): the finance manager writes
leave exactly like the HR manager. The failure this pins is a screen that opens for
a role and then refuses its save, which is what happened when the department
workbook gate was reused as the generic leave write gate. The department Excel
export, return and compare stay HR only (Mo, 23 Nov 2026) and are hidden from
finance instead of failing after the form is filled.
"""
import ast
import re
from datetime import date, datetime
from pathlib import Path
from decimal import Decimal

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.main import app
from app.models import AdminAccount, AdminSession
from app.security import hash_password
from app.write_guards import credential_write_guard, hr_write_guard, leave_write_guard
from tests.test_roles import csrf, role_client, three_clients  # noqa: F401

HR, FINANCE, ASSISTANT = "system_admin", "finance", "assistant_manager"


def _role_bundle(dependant):
    """The role tuple a route's dependency graph carries, or None when it only requires a login."""
    bundle = None
    for dep in dependant.dependencies:
        for cell in getattr(dep.call, "__closure__", None) or ():
            try:
                value = cell.cell_contents
            except ValueError:
                continue
            if isinstance(value, tuple) and value and all(isinstance(item, str) for item in value):
                bundle = frozenset(value)
    return bundle


def _all_routes():
    """Every route in the app, including the ones behind an included router."""
    for route in app.router.routes:
        if isinstance(route, APIRoute):
            yield route
        else:
            for inner in getattr(getattr(route, "original_router", None), "routes", ()) or ():
                if isinstance(inner, APIRoute):
                    yield inner


def _leave_routes():
    routes = []
    for route in _all_routes():
        if route.path.startswith("/leave"):
            routes.append((route.path, route.methods, _role_bundle(route.dependant), route))
    return routes


def _screen_of(post_path, get_paths):
    """The GET screen a POST belongs to: the longest GET path it sits under."""
    candidates = [path for path in get_paths
                  if post_path == path or post_path.startswith(path.rstrip("/") + "/")]
    return max(candidates, key=len) if candidates else None


def _path_pattern(route_path):
    return re.compile("^" + re.sub(r"\{[^}]+\}", r"[^/]+", route_path) + "$")


def test_every_leave_save_accepts_the_roles_its_screen_opens_to():
    routes = _leave_routes()
    get_paths = [path for path, methods, _, _ in routes if "GET" in methods]
    get_roles = {path: roles for path, methods, roles, _ in routes if "GET" in methods}
    checked = 0
    for path, methods, roles, _ in routes:
        if "POST" not in methods:
            continue
        screen = _screen_of(path, get_paths)
        assert screen is not None, f"{path} has no screen behind it"
        assert roles is not None, f"{path} has no role gate"
        # A save may be narrower than the screen that opens it (one screen, several POSTs with their own gates);
        # it must never accept a role the screen does not open to. Main, 5 Dec 2026.
        assert roles <= get_roles[screen], (path, sorted(roles), screen, sorted(get_roles[screen] or ()))
        checked += 1
    assert checked >= 30, checked


def test_no_leave_module_uses_the_hr_only_department_gate():
    import glob
    for path in sorted(glob.glob("app/leave_*.py")):
        source = open(path, encoding="utf-8").read()
        assert "department_workbook_store import _guard" not in source, path
        assert "department_workbook_store import _guard," not in source, path


def _guard_session(role):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    account = AdminAccount(username=f"u-{role}", password_hash=hash_password("Guard-Password-123!"),
                           display_name="x", role=role, active=True, session_version=1)
    db.add(account)
    db.flush()
    db.add(AdminSession(id="s-" + role, admin_account_id=account.id))
    db.commit()
    identity = dict(actor_id=account.id, session_id="s-" + role, session_version=1, expected_epoch=None)
    return engine, db, identity


@pytest.mark.parametrize("role,allowed", [(HR, True), (FINANCE, True), (ASSISTANT, False)])
def test_the_leave_write_gate_accepts_the_roles_that_open_the_leave_screens(role, allowed):
    engine, db, identity = _guard_session(role)
    try:
        if allowed:
            assert leave_write_guard(db, **identity).role == role
        else:
            with pytest.raises(ValueError):
                leave_write_guard(db, **identity)
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize("role,allowed", [(HR, True), (FINANCE, False)])
def test_the_department_file_gate_stays_hr_only(role, allowed):
    """The export, return and compare files carry leave balances: HR only (Mo, 23 Nov 2026)."""
    engine, db, identity = _guard_session(role)
    try:
        if allowed:
            assert hr_write_guard(db, **identity).role == role
        else:
            with pytest.raises(ValueError):
                hr_write_guard(db, **identity)
            with pytest.raises(ValueError):
                credential_write_guard(db, roles=(HR,), **identity)
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize("role,allowed", [(HR, True), (FINANCE, False)])
def test_the_department_file_handlers_own_gate_refuses_finance(role, allowed):
    """The gate the export, return and compare handlers actually call, not only the guard under it."""
    from app.department_workbook_store import _guard
    engine, db, identity = _guard_session(role)
    try:
        if allowed:
            assert _guard(db, **identity).role == role
        else:
            with pytest.raises(ValueError):
                _guard(db, **identity)
    finally:
        db.close()
        engine.dispose()


LEAVE_PAGES = [
    "/leave", "/leave/workbench", "/leave/opening", "/leave/month-review", "/leave/month-preview",
    "/leave/late-year-preservation", "/leave/legacy-import", "/leave/policies", "/leave/policies/impact",
    "/leave/departments", "/leave/insurance-years", "/leave/tier-recalc",
    "/leave/cash-out/1", "/leave/adjustment/1", "/leave/zero-decision/1", "/leave/carry-expiry/1",
    "/leave/opening-rebind/1", "/leave/carry-consumption/1", "/leave/termination-evidence/x",
    "/leave/termination-decision/x", "/leave/payroll-day-handoff?employee_id=1",
]


@pytest.mark.parametrize("page", LEAVE_PAGES)
def test_no_leave_page_offers_a_form_the_role_cannot_save(page, three_clients):
    admin, finance, assistant = three_clients
    posts = {path: roles for path, methods, roles, _ in _leave_routes() if "POST" in methods}
    patterns = [(_path_pattern(path), path, roles) for path, roles in posts.items()]
    for client, role in ((admin, HR), (finance, FINANCE), (assistant, ASSISTANT)):
        response = client.get(page, follow_redirects=False)
        if response.status_code != 200:
            continue  # this role cannot open the page at all: nothing is offered
        for tag in re.findall(r"<form\b[^>]*>", response.text):
            if not re.search(r'method="post"', tag, re.IGNORECASE):
                continue  # a GET filter form saves nothing
            found = re.search(r'action="(/leave[^"]*)"', tag)
            if not found:
                continue
            target = found.group(1).split("?")[0]
            match = next(((path, roles) for pattern, path, roles in patterns if pattern.match(target)), None)
            assert match is not None, (page, target, "no route behind this form")
            path, roles = match
            assert role in (roles or ()), (page, role, target, path, sorted(roles or ()))


def test_department_files_are_hidden_from_finance_and_shown_to_hr(three_clients):
    admin, finance, _ = three_clients
    hr_page = admin.get("/leave/departments")
    finance_page = finance.get("/leave/departments")
    assert hr_page.status_code == 200 and finance_page.status_code == 200
    for action in ("/leave/departments/return", "/leave/departments/compare"):
        assert action in hr_page.text, action
        assert action not in finance_page.text, action


# The failure this file exists for: a leave screen opens for a role and its save then
# hits the HR-only department gate inside the handler, which the route bundle cannot
# show. These helpers read app/ source and follow the calls from a handler to the gate.

_GATE_NAMES = {"_guard": "hr-dept", "hr_write_guard": "hr",
               "leave_write_guard": "leave", "credential_write_guard": "credential"}
_HR_GATES = {"hr", "hr-dept"}
APP_DIR = Path(__file__).resolve().parents[1] / "app"
HR_ONLY_GATE_FILES = {"department_workbook_store.py", "department_contract.py",
                      "department_fingerprint_workflow.py", "department_workflow_routes.py"}
# schedule_routes.py left this list on 5 Dec 2026: the schedules screen now uses its own
# HR, finance and assistant gate (schedule_write_guard), per Mo's 4 Dec 18:10/18:20 words through Main.


def _app_definitions():
    """Every function in app/: (module, qualname) -> (gates it calls, names it calls)."""
    defs, imports = {}, {}
    for path in sorted(APP_DIR.glob("*.py")):
        module = "app." + path.stem
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imports[module] = {
            (alias.asname or alias.name): (node.module, alias.name)
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app")
            for alias in node.names
        }

        def visit(node, prefix):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qualname = prefix + child.name
                    gates, calls = set(), set()
                    for sub in ast.walk(child):
                        if isinstance(sub, ast.Name) and sub.id in _GATE_NAMES:
                            gates.add(_GATE_NAMES[sub.id])
                        elif isinstance(sub, ast.Attribute) and sub.attr in _GATE_NAMES:
                            gates.add(_GATE_NAMES[sub.attr])
                        elif isinstance(sub, ast.Call):
                            func = sub.func
                            if isinstance(func, ast.Name):
                                calls.add(func.id)
                            elif isinstance(func, ast.Attribute):
                                calls.add(func.attr)
                    defs[(module, qualname)] = (gates, calls)
                    visit(child, qualname + ".")
                else:
                    visit(child, prefix)

        visit(tree, "")
    return defs, imports


def _hr_gate_chain(module, qualname):
    """The call chain from a handler to an HR-only gate, or None when it never reaches one."""
    defs, imports = _app_definitions()

    def resolve(mod, name):
        found = set()
        if (mod, name) in defs:
            found.add((mod, name))
        if name in imports.get(mod, {}):
            source_module, source_name = imports[mod][name]
            if (source_module, source_name or name) in defs:
                found.add((source_module, source_name or name))
        found |= {(m, q) for (m, q) in defs
                  if m == mod and (q == name or q.endswith("." + name))}
        return found

    def walk(mod, qual, seen, path):
        if (mod, qual) in seen:
            return None
        seen.add((mod, qual))
        gates, calls = defs.get((mod, qual), (set(), set()))
        if gates & _HR_GATES:
            return path
        for callee in calls:
            for target in resolve(mod, callee):
                found = walk(target[0], target[1], seen, path + [target])
                if found:
                    return found
        return None

    return walk(module, qualname, set(), [(module, qualname)])


def test_only_the_department_files_call_the_hr_only_gate():
    """Mo's 23 Nov rule: the HR-only gate belongs to the department export, return and compare."""
    defs, _ = _app_definitions()
    callers = {module.split(".")[-1] + ".py" for (module, _q), (gates, _c) in defs.items()
               if gates & _HR_GATES}
    assert callers == HR_ONLY_GATE_FILES, sorted(callers ^ HR_ONLY_GATE_FILES)


@pytest.mark.parametrize("page", LEAVE_PAGES)
def test_no_form_finance_sees_posts_to_a_route_that_refuses_finance(page, three_clients):
    """What a finance manager actually sees: no visible form whose save hits the HR-only gate."""
    _admin, finance, _assistant = three_clients
    posts = [(path, roles, route) for path, methods, roles, route in _leave_routes() if "POST" in methods]
    patterns = [(_path_pattern(path), path, roles, route) for path, roles, route in posts]
    response = finance.get(page, follow_redirects=False)
    if response.status_code != 200:
        return  # finance cannot open the page: nothing is offered to it
    for tag in re.findall(r"<form\b[^>]*>", response.text):
        if not re.search(r'method="post"', tag, re.IGNORECASE):
            continue
        found = re.search(r'action="([^"]*)"', tag)
        target = (found.group(1) if found and found.group(1) else page).split("?")[0]
        if not target.startswith("/leave"):
            continue  # the sign-out form and other page chrome are not a leave save
        match = next(((path, roles, route) for pattern, path, roles, route in patterns
                      if pattern.match(target)), None)
        assert match is not None, (page, target, "no route behind this form")
        _path, roles, route = match
        assert FINANCE in (roles or ()), (page, target, "finance is refused by the route")
        chain = _hr_gate_chain(route.endpoint.__module__, route.endpoint.__qualname__)
        assert chain is None, (page, target, [f"{m}:{q}" for m, q in chain])


def test_finance_sees_the_leave_save_forms_it_can_use(three_clients):
    """The walk above must not pass by finding nothing: finance sees these saves."""
    _admin, finance, _assistant = three_clients
    seen = []
    for page in ("/leave", "/leave/opening", "/leave/legacy-import"):
        response = finance.get(page, follow_redirects=False)
        assert response.status_code == 200, page
        for tag in re.findall(r"<form\b[^>]*>", response.text):
            if not re.search(r'method="post"', tag, re.IGNORECASE):
                continue
            found = re.search(r'action="(/leave[^"]*)"', tag)
            if found:
                seen.append(found.group(1))
    assert "/leave/records" in seen and "/leave/opening/review" in seen, seen
