"""Mo, 28 Nov 2026 17:32 ("شيله", WhatsApp): the reopen-payroll button and capability are removed."""
from pathlib import Path

import app.ai_agent as ai
from app.main import app


def test_no_reopen_route_exists():
    assert not [r.path for r in app.routes if "reopen" in getattr(r, "path", "")]


def test_ai_cannot_propose_or_run_a_reopen():
    assert "reopen_payroll_run" not in ai.ALLOWED_ACTIONS
    try:
        ai.execute_plan({"action": "reopen_payroll_run", "payroll_run_id": 1, "reason": "x"}, "tester", db=None)
    except Exception:
        pass
    else:
        raise AssertionError("a reopen plan must not execute")


def test_run_page_template_has_no_reopen_form():
    html = (Path(__file__).resolve().parents[1] / "app" / "templates" / "payroll_run.html").read_text(encoding="utf-8")
    assert "/reopen" not in html and "إعادة فتح المسير" not in html


def test_no_route_or_module_can_put_a_closed_month_back():
    """Item 7 of the seven decisions (a delegated decision of 10 Dec 2026): the capability is closed in the code too, not only by the
    missing button. No route handler reaches the function that did it, no other module calls it, and the one place
    that still writes the status is that unwired function. Reading the status stays allowed: filters and labels name
    it, and nothing here forbids that."""
    import inspect
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None:
            continue
        assert "reopen_payroll_run" not in inspect.getsource(endpoint), getattr(route, "path", "?")
    app_dir = Path(__file__).resolve().parents[1] / "app"
    callers = sorted(p.name for p in app_dir.glob("*.py")
                     if p.name != "payroll_workflow.py" and "reopen_payroll_run(" in p.read_text(encoding="utf-8"))
    assert callers == []
    writers = sorted(p.name for p in app_dir.glob("*.py")
                     if 'run.status = "reopened"' in p.read_text(encoding="utf-8"))
    assert writers == ["payroll_workflow.py"]
