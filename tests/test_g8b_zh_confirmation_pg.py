"""Owner decision (Mo, 29 Nov 2026, option 3): every approval-type command given in Chinese needs an extra
explicit confirmation before it runs; Arabic and English behave as before. Real PG, real routes, synthetic data."""
from datetime import UTC, datetime, timedelta

import pytest

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")


def _setup(c, monkeypatch, question):
    import app.ai_agent as agent
    import app.ai_gateway as gateway
    from app.models import AICommandApproval
    monkeypatch.setattr(gateway, "SessionLocal", c.factory)
    monkeypatch.setattr(agent, "SessionLocal", c.factory)
    _login(c)
    tok = _csrf(c.get("/payroll"))
    r = c.post("/payroll", data={"csrf_token": tok, "year": "2026", "month": "10"}, follow_redirects=False)
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    plan = {"action": "approve_payroll_run", "payroll_run_id": run_id, "summary": "synthetic"}
    with c.factory() as db:
        plan["_confirmation_snapshot"] = gateway.build_confirmation_preview(plan, session=db)["snapshot"]
    token = "zhtok-" + datetime.now(UTC).strftime("%H%M%S%f")
    with c.factory.begin() as db:
        db.add(AICommandApproval(token_hash=gateway._token_hash(token), actor="pg-admin", question=question,
                                 plan_json=gateway._canonical_json(plan), plan_hash=gateway.plan_hash(plan),
                                 status="pending", created_at=datetime.now(UTC),
                                 expires_at=datetime.now(UTC) + timedelta(minutes=10)))
    receipt = gateway.review_receipt(token, "pg-admin", gateway.plan_hash(plan))
    return run_id, token, receipt, tok


def _run_status(c, run_id):
    from app.models import PayrollRun
    with c.factory() as db:
        return db.get(PayrollRun, run_id).status


def _token_status(c, token):
    import app.ai_gateway as gateway
    from app.models import AICommandApproval
    from sqlalchemy import select
    with c.factory() as db:
        return db.scalar(select(AICommandApproval.status).where(
            AICommandApproval.token_hash == gateway._token_hash(token)))


def _approve(c, tok, token, receipt, **extra):
    return c.post("/ai/approve", data={"csrf_token": tok, "token": token, "review_receipt": receipt, **extra},
                  follow_redirects=False)


def test_chinese_command_needs_the_extra_confirmation_then_runs_once(pgapp, monkeypatch):
    run_id, token, receipt, tok = _setup(pgapp, monkeypatch, "批准2026年10月的工资单")
    r = _approve(pgapp, tok, token, receipt)
    assert _run_status(pgapp, run_id) == "draft" and _token_status(pgapp, token) == "pending"
    assert "تأكيد إضافي صريح" in r.text            # UI is Arabic here: the refusal is shown in Arabic
    _approve(pgapp, tok, token, receipt, zh_confirmed="wrong-value")      # only the exact value counts
    assert _run_status(pgapp, run_id) == "draft"
    _approve(pgapp, tok, token, receipt, zh_confirmed="confirmed")
    assert _run_status(pgapp, run_id) == "approved"


def test_chinese_ui_language_also_needs_it_even_for_an_arabic_command(pgapp, monkeypatch):
    run_id, token, receipt, tok = _setup(pgapp, monkeypatch, "اعتمد مسير رواتب أكتوبر")
    pgapp.cookies.set("my_hr_language", "zh")
    r = _approve(pgapp, tok, token, receipt)
    assert _run_status(pgapp, run_id) == "draft" and "额外的明确确认" in r.text
    _approve(pgapp, tok, token, receipt, zh_confirmed="confirmed")
    assert _run_status(pgapp, run_id) == "approved"


@pytest.mark.parametrize("lang,question", [("ar", "اعتمد مسير رواتب أكتوبر"), ("en", "Approve the October payroll run")])
def test_arabic_and_english_commands_are_unchanged(pgapp, monkeypatch, lang, question):
    run_id, token, receipt, tok = _setup(pgapp, monkeypatch, question)
    pgapp.cookies.set("my_hr_language", lang)
    _approve(pgapp, tok, token, receipt)
    assert _run_status(pgapp, run_id) == "approved"


@pytest.mark.parametrize("lang,question,expected", [
    ("zh", "批准工资单", True), ("ar", "批准工资单", True), ("ar", "اعتمد المسير", False),
    ("en", "approve the run", False), ("en", "Approve 员工 MY-0001's advance", True), ("ar", "", False)])
def test_rule_matrix(lang, question, expected):
    from app.ai_gateway import zh_confirmation_required
    assert zh_confirmation_required(question, lang) is expected


def test_review_screen_shows_the_checkbox_only_for_chinese(pgapp, monkeypatch):
    run_id, token, receipt, tok = _setup(pgapp, monkeypatch, "批准2026年10月的工资单")
    r = pgapp.post("/ai/review", data={"csrf_token": tok, "token": token})
    assert r.status_code == 200 and 'name="zh_confirmed"' in r.text
    pgapp.cookies.set("my_hr_language", "en")
    from app.models import AICommandApproval
    import app.ai_gateway as gateway
    with pgapp.factory.begin() as db:
        rec = db.query(AICommandApproval).filter_by(token_hash=gateway._token_hash(token)).one()
        rec.question = "approve the run"
    r = pgapp.post("/ai/review", data={"csrf_token": tok, "token": token})
    assert r.status_code == 200 and 'name="zh_confirmed"' not in r.text
    assert "Final confirmation" in r.text


@pytest.mark.parametrize("bad", ["confirmed", 1, "true", None])
def test_non_bool_confirmation_is_refused_and_the_request_stays_pending(pgapp, monkeypatch, bad):
    """Real pending token for a Chinese command: a truthy non-bool must never count as the confirmation."""
    import app.ai_gateway as gateway
    from app.ai_errors import LocalizedValueError
    run_id, token, receipt, tok = _setup(pgapp, monkeypatch, "批准2026年10月的工资单")
    with pytest.raises(LocalizedValueError):
        gateway.approve_command(token, "pg-admin", "ar", zh_confirmed=bad)
    assert _run_status(pgapp, run_id) == "draft" and _token_status(pgapp, token) == "pending"
    gateway.approve_command(token, "pg-admin", "ar", zh_confirmed=True)       # the real bool still works
    assert _run_status(pgapp, run_id) == "approved"
