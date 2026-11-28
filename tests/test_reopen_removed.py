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
