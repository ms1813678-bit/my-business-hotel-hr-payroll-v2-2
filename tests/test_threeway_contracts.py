"""U0: the contract module and plugin seam behave as documented."""
import types
from datetime import date

from fastapi import APIRouter, FastAPI

from app import threeway_plugins
from app.threeway_types import ISSUE_CODES, SOURCES, DayFacts, Issue, Verdict


def test_contract_shapes():
    assert SOURCES == ("fingerprint", "schedule", "department")
    assert len(set(ISSUE_CODES)) == len(ISSUE_CODES)
    facts = DayFacts(source="fingerprint", employee_id=1, work_date=date(2026, 12, 4))
    assert facts.punch_count == 0 and facts.clock_in is None
    verdict = Verdict(employee_id=1, work_date=date(2026, 12, 4), status="review",
                      issues=(Issue(code=ISSUE_CODES[0], sources=("schedule", "fingerprint")),))
    assert verdict.issues[0].code in ISSUE_CODES


def test_plugin_registration_adds_routes_and_text(monkeypatch):
    module = types.ModuleType("fake_threeway_plugin")
    router = APIRouter()
    router.add_api_route("/_u0_probe", lambda: {"ok": True})
    module.router = lambda templates: router
    module.TEXT = {"en": {"نص تجريبي U0": "U0 probe text"}, "zh": {"نص تجريبي U0": "U0 探测文本"}}
    import sys
    sys.modules["fake_threeway_plugin"] = module
    from app import i18n
    app = FastAPI()
    assert threeway_plugins.register_plugins(app, None, modules=("fake_threeway_plugin",)) == ["fake_threeway_plugin"]
    from fastapi.testclient import TestClient
    assert TestClient(app).get("/_u0_probe").json() == {"ok": True}
    assert i18n.EN["نص تجريبي U0"] == "U0 probe text" and i18n.ZH["نص تجريبي U0"].startswith("U0")
    i18n.EN.pop("نص تجريبي U0", None); i18n.ZH.pop("نص تجريبي U0", None)
    del sys.modules["fake_threeway_plugin"]


def test_main_app_registers_every_plugin_module():
    """Every registered module loads through the seam, and any wording it declares reached the catalog."""
    from importlib import import_module

    from app import i18n
    from app.main import app
    assert app is not None
    for name in threeway_plugins.PLUGIN_MODULES:
        module = import_module(name)
        text = getattr(module, "TEXT", None) or {}
        for arabic, english in text.get("en", {}).items():
            assert i18n.EN[arabic] == english
            assert arabic in i18n.ZH
