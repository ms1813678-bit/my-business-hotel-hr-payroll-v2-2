"""The four insurance-years routes the router adds match the golden guard entries exactly, (guard dependencies themselves are pinned by test_role_matrix_static and the golden file).
(The real app only gets the router after the two main.py lines are added at assembly; this test mounts it on a bare app.)"""
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.templating import Jinja2Templates

from app.insurance_years_routes import insurance_years_router

ROOT = Path(__file__).resolve().parents[1]


def test_router_routes_equal_the_golden_entries():
    app = FastAPI()
    app.include_router(insurance_years_router(Jinja2Templates(directory=str(ROOT / 'app' / 'templates'))))
    mounted = {f'{m.upper()} {path}' for path, ops in app.openapi()['paths'].items() for m in ops
               if '/leave/insurance-years' in path}
    golden = json.loads((ROOT / 'tests' / 'golden_route_guards.json').read_text())
    mine = {k for k in golden if '/leave/insurance-years' in k}
    assert mounted == mine and len(mine) == 4


def test_real_app_registers_the_four_insurance_years_routes():
    from app.main import app as real_app
    golden = json.loads((ROOT / 'tests' / 'golden_route_guards.json').read_text())
    mine = {k for k in golden if '/leave/insurance-years' in k}
    mounted = {f'{m.upper()} {path}' for path, ops in real_app.openapi()['paths'].items() for m in ops
               if '/leave/insurance-years' in path}
    assert mounted == mine and len(mine) == 4
