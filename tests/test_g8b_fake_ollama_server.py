"""Group 8ب: the public assistant entry points against a fake Ollama server.

The fake speaks the two Ollama endpoints the app uses (GET /api/tags, POST /api/chat)
over a real loopback socket, so the real pinned-loopback transport, status probe, request
payload and error mapping are exercised end to end. NO real model runs here: answer
quality, Arabic/Chinese fluency, speed and memory on the hotel laptop are NOT proven.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import app.ai_assistant as ai
from app import ai_agent


class _Fake:
    def __init__(self):
        self.models = ["qwen2.5:3b"]
        self.chat_reply = {"message": {"role": "assistant", "content": "جواب"}}
        self.chat_delay = 0.0
        self.chat_status = 200
        self.raw_body = None
        self.tags_delay = 0.0
        self.requests = []


@pytest.fixture()
def fake(monkeypatch):
    state = _Fake()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            time.sleep(state.tags_delay)
            state.requests.append(("GET", self.path, None))
            self._send(200, {"models": [{"name": n} for n in state.models]})

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            state.requests.append(("POST", self.path, json.loads(raw)))
            time.sleep(state.chat_delay)
            self._send(state.chat_status, state.raw_body if state.raw_body is not None else state.chat_reply)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ai, "OLLAMA_BASE_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setattr(ai, "OLLAMA_MODEL", "qwen2.5:3b")
    yield state
    srv.shutdown()
    srv.server_close()


def test_status_ready_when_model_installed(fake):
    st = ai.local_model_status("ar")
    assert st["available"] is True and st["server"] is True


def test_status_server_up_but_model_missing(fake):
    fake.models = ["llama3:8b"]
    st = ai.local_model_status("en")
    assert st["available"] is False and st["server"] is True


def test_status_accepts_tagged_variant_not_prefix_lookalike(fake):
    fake.models = ["qwen2.5:3b-instruct-q4"]
    assert ai.local_model_status()["available"] is False
    fake.models = ["qwen2.5:3b:latest"]
    assert ai.local_model_status()["available"] is True


def test_status_survives_a_slow_server_within_probe_timeout(fake, monkeypatch):
    fake.tags_delay = 1.2  # slower than the old 0.8 s probe limit
    assert ai.STATUS_TIMEOUT_SECONDS > 1.2
    assert ai.local_model_status()["available"] is True


def test_status_unavailable_when_probe_times_out(fake, monkeypatch):
    monkeypatch.setattr(ai, "STATUS_TIMEOUT_SECONDS", 0.2)
    fake.tags_delay = 0.8
    st = ai.local_model_status()
    assert st["available"] is False and st["server"] is False


QUESTION = "اشرح لي وضع الشركة بشكل عام"  # not a structured HR query: goes to the model


def test_question_reaches_model_with_pinned_options(fake):
    out = ai.ask_local_model(QUESTION, {"metrics": {"active_employees": 3}}, "ar")
    assert out == "جواب"
    method, path, body = [r for r in fake.requests if r[0] == "POST"][0]
    assert path == "/api/chat" and body["model"] == "qwen2.5:3b"
    assert body["stream"] is False
    assert body["options"]["temperature"] <= 0.2 and body["options"]["num_predict"] > 0
    assert body["keep_alive"] == ai.KEEP_ALIVE
    assert "format" not in body
    system = body["messages"][0]["content"]
    assert system == ai.build_system_prompt("ar")
    assert "active_employees" in body["messages"][1]["content"]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_system_prompt_per_language_forbids_changes(lang):
    p = ai.build_system_prompt(lang)
    assert p and p != ai.build_system_prompt("ar" if lang != "ar" else "en")


def test_empty_model_answer_is_an_error_so_fallback_is_used(fake):
    fake.chat_reply = {"message": {"content": "   "}}
    with pytest.raises(RuntimeError):
        ai.ask_local_model(QUESTION, {}, "ar")


@pytest.mark.parametrize("body", [b"not json", b"\xff\xfe", b"[]", b'{"message": 5}'])
def test_garbage_replies_never_become_answers(fake, body):
    fake.raw_body = body
    with pytest.raises(RuntimeError):
        ai.ask_local_model(QUESTION, {}, "ar")


def test_http_500_is_a_runtime_error(fake):
    fake.chat_status = 500
    fake.chat_reply = {"error": "boom"}
    with pytest.raises(RuntimeError):
        ai.ask_local_model(QUESTION, {}, "ar")


def test_slow_generation_times_out_as_runtime_error(fake, monkeypatch):
    monkeypatch.setattr(ai, "GENERATION_TIMEOUT_SECONDS", 0.3)
    fake.chat_delay = 1.0
    with pytest.raises(RuntimeError):
        ai.ask_local_model(QUESTION, {}, "ar")


def test_generation_timeout_covers_cold_cpu_load():
    assert ai.GENERATION_TIMEOUT_SECONDS >= 60


def test_json_helper_uses_json_format_and_zero_temperature(fake):
    fake.chat_reply = {"message": {"content": '{"action": "x"}'}}
    assert ai.ask_local_model_json("sys", "usr") == {"action": "x"}
    body = [r for r in fake.requests if r[0] == "POST"][0][2]
    assert body["format"] == "json" and body["options"]["temperature"] == 0


def test_json_helper_rejects_non_json(fake):
    fake.chat_reply = {"message": {"content": "sure! here you go"}}
    with pytest.raises(RuntimeError):
        ai.ask_local_model_json("sys", "usr")


def test_plan_path_is_deterministic_and_validates_action(fake):
    fake.chat_reply = {"message": {"content": '{"action": "drop_database"}'}}
    with pytest.raises(ValueError):
        ai_agent._json_plan("نفذ: شيء", {}, "ar")
    body = [r for r in fake.requests if r[0] == "POST"][0][2]
    assert body["format"] == "json" and body["options"]["temperature"] == 0
    assert body["keep_alive"] == ai.KEEP_ALIVE


def test_plan_path_rejects_prose_instead_of_json(fake):
    fake.chat_reply = {"message": {"content": "تم الاعتماد"}}
    with pytest.raises(ValueError):
        ai_agent._json_plan("نفذ: شيء", {}, "ar")


def test_nothing_but_loopback_was_contacted(fake, monkeypatch):
    import socket
    seen = []
    real = socket.socket.connect

    def spy(self, addr):
        seen.append(addr[0])
        return real(self, addr)

    monkeypatch.setattr(socket.socket, "connect", spy)
    ai.local_model_status()
    ai.ask_local_model(QUESTION, {}, "ar")
    assert seen and set(seen) == {"127.0.0.1"}


# ---- language purity of free-text answers (AR/EN/ZH must not mix) ----
@pytest.mark.parametrize("lang,good", [
    ("ar", "عدد الموظفين النشطين ثلاثة."),
    ("en", "There are three active employees."),
    ("zh", "目前有三名在职员工。"),
    ("en", "Ahmed Ali (أحمد علي) has 3 open advances."),
])
def test_answer_in_ui_language_is_returned(fake, lang, good):
    fake.chat_reply = {"message": {"content": good}}
    assert ai.ask_local_model(QUESTION, {}, lang) == good


@pytest.mark.parametrize("lang,bad", [
    ("ar", "There are three active employees in the hotel today."),
    ("en", "عدد الموظفين النشطين ثلاثة في الفندق اليوم."),
    ("zh", "There are three active employees."),
    ("en", "目前有三名在职员工，全部在岗。"),
    ("ar", "目前有三名在职员工。"),
])
def test_wrong_language_answer_is_refused_for_the_fallback(fake, lang, bad):
    fake.chat_reply = {"message": {"content": bad}}
    with pytest.raises(RuntimeError):
        ai.ask_local_model(QUESTION, {}, lang)


def test_language_check_edge_cases():
    assert ai.answer_matches_language("", "ar")
    assert ai.answer_matches_language("12345 !!!", "zh")
    assert ai.answer_matches_language("ok", "unknown-lang") is False
    assert ai.answer_matches_language("عدد 5", "ar")


# ---- v2: names and codes inside an answer are not "wrong script" ----
@pytest.mark.parametrize("lang,ans", [
    ("zh", "员工 Ahmed Ali 有三笔未结预支。"),
    ("ar", "عدد الموظفين 3 (Ahmed Ali, Sara)"),
    ("ar", "الموظف Ahmed Ali لديه ثلاث سلف"),
    ("zh", "MY-0005 的预支为 1500。"),
    ("en", "Ahmed Ali (أحمد علي) has 3 open advances."),
    ("ar", "الموظفون Ahmed و Sara و Omar و Ali و Hana و Mona و Sami و Yara"),
    ("en", 'The employee "أحمد علي" has three open advances.'),
    ("en", 'The assistant said "عدد الموظفين النشطين ثلاثة" about the count.'),
])
def test_names_codes_and_quoted_text_do_not_make_a_right_language_answer_wrong(lang, ans):
    assert ai.answer_matches_language(ans, lang)


@pytest.mark.parametrize("lang,ans", [
    ("zh", "There are three active employees."),
    ("ar", "There are three active employees in the hotel today."),
    ("ar", "The Local AI Assistant Is Not Available Now Please Try Again"),   # Title Case is not a name list
    ("zh", "Ahmed Ali has three open advances and Sara has two open advances."),
    ("en", "عدد الموظفين النشطين ثلاثة في الفندق اليوم."),
    ("en", "目前有三名在职员工，全部在岗。"),
])
def test_wrong_language_answers_stay_refused_even_with_names(lang, ans):
    assert not ai.answer_matches_language(ans, lang)


def test_words_copied_from_question_or_system_data_are_not_counted():
    assert ai.answer_matches_language("عدد الموظفين المنتظرين حاليا ثلاثة", "en", "عدد الموظفين المنتظرين حاليا ثلاثة")
    assert ai.answer_matches_language("لدى هنا سلفة واحدة", "ar", "")
    assert not ai.answer_matches_language("hello there my friend", "ar", "unrelated")


def test_ask_local_model_passes_question_and_context_as_known_text(fake):
    fake.chat_reply = {"message": {"content": "hanan mostafa لديها سلفة واحدة مفتوحة"}}
    out = ai.ask_local_model("اشرح لي وضع hanan mostafa", {"metrics": {}}, "ar")
    assert "hanan" in out
    fake.chat_reply = {"message": {"content": "hanan mostafa has one open advance with a long english sentence here"}}
    with pytest.raises(RuntimeError):
        ai.ask_local_model("اشرح لي حالة الموظفة", {"metrics": {}}, "ar")


def test_language_limit_boundary_small_foreign_share_passes_large_fails():
    assert ai.answer_matches_language("الموظف لديه ثلاث سلف مفتوحة open", "ar")          # ~15% foreign
    assert not ai.answer_matches_language("الموظف لديه ثلاث سلف مفتوحة open advance requests now", "ar")  # >50%
