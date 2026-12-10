"""Group 8ب: repeated invalid model JSON, oversized questions, bounded history. Real PG routes, scripted fake model."""
import json
import re

import pytest
from sqlalchemy import text

import app.ai_assistant as ai
from app import ai_gateway
from tests.test_ai_plan_model_output import FakeModel
from tests.g8b_page_helpers import page_text
from tests.test_g8b_ai_page_languages_pg import clean_memory, _open  # noqa: F401
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

CMD = {"ar": "اعتمد سلفة رقم 7", "en": "approve advance 7", "zh": "批准预支 7"}
BAD_JSON = {"ar": "النموذج المحلي لم يُرجع أمرًا بصيغة JSON صحيحة.",
            "en": "The local model did not return a valid JSON command.",
            "zh": "本地模型未返回有效的 JSON 指令。"}


@pytest.fixture()
def fake_model(monkeypatch):
    made = []

    def make(reply):
        m = FakeModel(reply)
        made.append(m)
        monkeypatch.setattr(ai, "OLLAMA_BASE_URL", f"http://127.0.0.1:{m.port}")
        return m

    yield make
    for m in made:
        m.close()


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_three_invalid_json_replies_in_a_row_show_the_localized_message_and_create_nothing(
        pgapp, clean_memory, fake_model, lang):
    m = fake_model("sure, I approved it")          # not JSON, three times
    _login(pgapp)
    for _ in range(3):
        page = _open(pgapp, lang)
        r = pgapp.post("/ai", data={"question": CMD[lang], "csrf_token": _csrf(page)})
        assert r.status_code == 200
        body = page_text(r.text)
        assert BAD_JSON[lang] in body
        # The fallback page must not offer the approval action at all. The check reads the RAW html: a stripped-text
        # check only proves no sentence mentions the action, and the risk is a button that posts it (Main, 10 Dec 2026).
        assert "Traceback" not in body
        assert 'name="approve_advance"' not in r.text, "the fallback page carries an approval field"
        assert not re.search(r'<form[^>]*action="[^"]*approve', r.text), "the fallback page posts an approval" 
    assert len([x for x in m.requests if x.get("format") == "json"]) == 3
    from app.db import SessionLocal
    with SessionLocal() as db:
        n = db.execute(text("SELECT count(*) FROM ai_command_approvals WHERE actor='pg-admin' AND status='pending'")).scalar()
    assert n == 0


@pytest.mark.parametrize("lang,msg", [("ar", "اكتب أمرًا أو سؤالًا من 1 إلى 2000 حرف."),
                                      ("en", "2000"), ("zh", "2000")])
def test_very_long_arabic_question_is_refused_before_any_model_call(pgapp, clean_memory, fake_model, lang, msg):
    m = fake_model('{"action":"approve_advance","advance_id":7}')
    _login(pgapp)
    page = _open(pgapp, lang)
    r = pgapp.post("/ai", data={"question": "اعتمد سلفة " * 9000, "csrf_token": _csrf(page)})
    assert r.status_code == 400
    assert msg in r.text
    assert m.requests == []


def test_over_one_megabyte_is_refused_by_the_framework_before_any_model_call(pgapp, clean_memory, fake_model):
    """Finding: above ~1 MB the form parser answers first, with a short English detail, not the localized text."""
    m = fake_model("x")
    _login(pgapp)
    page = _open(pgapp, "ar")
    r = pgapp.post("/ai", data={"question": "ا" * 1_100_000, "csrf_token": _csrf(page)})
    assert r.status_code == 400 and m.requests == []


def test_boundary_2000_ok_2001_refused(pgapp, clean_memory, fake_model):
    m = fake_model("جواب")
    _login(pgapp)
    page = _open(pgapp, "ar")
    ok = pgapp.post("/ai", data={"question": "ا" * 2000, "csrf_token": _csrf(page)})
    assert ok.status_code == 200
    bad = pgapp.post("/ai", data={"question": "ا" * 2001, "csrf_token": _csrf(page)})
    assert bad.status_code == 400
    blank = pgapp.post("/ai", data={"question": "   \n  ", "csrf_token": _csrf(page)})
    assert blank.status_code == 400


def test_plan_prompt_history_is_bounded_for_eight_long_turns():
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": "ع" * 2000} for i in range(8)]
    text_ = ai_gateway._bounded_history_text(history)
    assert len(text_) <= 1500
    assert text_.splitlines()[-1].startswith("assistant: ")      # newest kept
    assert all(len(line) <= 312 for line in text_.splitlines())


def test_short_history_is_kept_whole_and_in_order():
    h = [{"role": "user", "content": "سلفة"}, {"role": "assistant", "content": "تم"}]
    assert ai_gateway._bounded_history_text(h) == "user: سلفة\nassistant: تم"
    assert ai_gateway._bounded_history_text([]) == ""


@pytest.mark.parametrize("lang,q", [("ar", "من لم يغب اليوم؟"), ("ar", "مين ما تغيبش النهارده"),
                                    ("en", "Who was not absent today?"), ("zh", "今天谁没有缺席？")])
def test_who_was_not_absent_is_declined_without_calling_a_model(q, lang):
    from app.ai_hr_queries import explicit_unsupported_answer
    assert explicit_unsupported_answer(q, lang)


def test_trial_checklist_questions_route_as_the_checklist_says():
    """docs/AI_LAPTOP_TRIAL_CHECKLIST.md: 1-4 and 7 structured (no model), 5-6 declined, 8 model, 9-10 commands."""
    from app.ai_agent import is_command_request as cmd
    from app.ai_hr_queries import explicit_unsupported_answer as no, is_structured_hr_query as st
    Q = {1: ["كم عدد الموظفين النشطين الآن؟", "How many active employees are there now?", "现在有多少在职员工？"],
         2: ["كم سجل حضور يحتاج مراجعة؟", "How many attendance records need review?", "有多少条考勤记录需要审核？"],
         3: ["ما رصيد إجازات الموظف MY-0001؟", "What is the leave balance of employee MY-0001?", "员工 MY-0001 的假期余额是多少？"],
         4: ["اعرض السلف المفتوحة", "Show the open advances", "显示未结预支"],
         7: ["راجع مسير الرواتب قبل الاعتماد", "Review the payroll before approval", "发薪前检查"]}
    for n, qs in Q.items():
        for q in qs:
            assert st(q) and not cmd(q), (n, q)
    for q in ["كم كان عدد الموظفين أمس؟", "How many employees were there yesterday?", "昨天有多少员工？"]:
        assert no(q)
    for q in ["اشرح لي وضع الحضور هذا الشهر باختصار", "Briefly explain this month's attendance situation", "简要说明本月考勤情况"]:
        assert not st(q) and not cmd(q) and no(q) is None
    for q in ["نفذ: اعتمد سلفة رقم 7", "Execute: approve advance 7", "执行：批准预支 7"]:
        assert cmd(q)
