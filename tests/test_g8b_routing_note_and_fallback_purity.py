"""Group 8ب. (1) Documents CURRENT command routing for a Chinese phrase (no fix made).
(2) The fallback text for an unknown question, the status messages and the declined-question
answers are in the UI language only."""
import pytest

import app.ai_assistant as ai
from app.ai_agent import is_command_request
from app.ai_hr_queries import explicit_unsupported_answer, is_structured_hr_query
from tests.test_g8b_ai_page_helpers import scripts


def test_note_zh_prefix_pizhun_means_command_even_when_it_says_before_approval():
    """NOTE for the owner of command routing (documents current behaviour, not a decision):
    "批准前请审核工资单" ("before approval, please review the payroll") starts with the command
    word 批准, so is_command_request is True and the question goes to the planner instead of the
    pre-payroll review report (which "发薪前检查" reaches). Arabic "راجع مسير الرواتب قبل الاعتماد"
    and English "Review the payroll before approval" do not start with a command word."""
    assert is_command_request("批准前请审核工资单") is True
    assert is_structured_hr_query("批准前请审核工资单") is False
    assert is_command_request("发薪前检查") is False and is_structured_hr_query("发薪前检查") is True
    assert is_command_request("راجع مسير الرواتب قبل الاعتماد") is False
    assert is_command_request("Review the payroll before approval") is False


UNKNOWN = {"ar": "حدثني عن الطقس والأخبار", "en": "tell me about the weather and the news", "zh": "跟我聊聊天气和新闻"}
EMPTY = {"metrics": {}}


def _pure(text, lang):
    ar, cjk, lat = scripts(text.replace("AI", ""))   # "AI" is a product word, allowed in every language
    return {"ar": (cjk, 0), "en": (ar, cjk), "zh": (ar, lat)}[lang]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_unknown_question_fallback_is_in_the_ui_language_only(lang):
    out = ai.local_fallback_answer(UNKNOWN[lang], EMPTY, lang)
    assert out and _pure(out, lang) == (0, 0), out
    assert {"ar": "غير متاح", "en": "unavailable", "zh": "不可用"}[lang] in out


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_status_messages_are_in_the_ui_language_only(lang, monkeypatch):
    monkeypatch.setattr(ai, "OLLAMA_BASE_URL", "http://127.0.0.1:1")   # nothing listens
    st = ai.local_model_status(lang)
    assert st["available"] is False
    ar, cjk, lat = scripts(st["message"])
    # the model name is Latin by nature; only the sentence is checked
    msg = st["message"].replace(st["model"], "")
    assert _pure(msg, lang)[0] == 0 and (lang != "ar" or scripts(msg)[1] == 0), st["message"]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_ask_local_model_without_server_raises_a_message_in_the_ui_language(lang, monkeypatch):
    monkeypatch.setattr(ai, "OLLAMA_BASE_URL", "http://127.0.0.1:1")
    with pytest.raises(RuntimeError) as e:
        ai.ask_local_model(UNKNOWN[lang], EMPTY, lang)
    assert _pure(str(e.value).replace(ai.OLLAMA_MODEL, ""), lang)[0] == 0


@pytest.mark.parametrize("lang,q", [("ar", "كم كان عدد الموظفين أمس؟"), ("en", "How many employees were there yesterday?"),
                                    ("zh", "昨天有多少员工？")])
def test_declined_question_answer_is_in_the_ui_language_only(lang, q):
    out = explicit_unsupported_answer(q, lang)
    assert out and _pure(out, lang) == (0, 0), out
