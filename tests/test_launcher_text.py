"""Launcher message language: MYHOTEL_LANG, Arabic by default, each message in one language only."""
import re
import threading

import pytest

from app import app_window, launch_guard, launcher, launcher_text
from tests.test_launch_guard import make_root

ARABIC = re.compile(r"[\u0600-\u06FF]")
CJK = re.compile(r"[\u4e00-\u9fff]")
LATIN_WORD = re.compile(r"[A-Za-z]{2,}")


def test_language_rule():
    assert launcher_text.language({}) == "ar"
    assert launcher_text.language({"MYHOTEL_LANG": "EN"}) == "en"
    assert launcher_text.language({"MYHOTEL_LANG": " zh "}) == "zh"
    assert launcher_text.language({"MYHOTEL_LANG": "fr"}) == "ar"
    assert launcher_text.language({"MYHOTEL_LANG": ""}) == "ar"
    assert launcher_text.language({"MYHOTEL_LANG": None}) == "ar"


def test_windows_display_language_is_not_used():
    # Only the MYHOTEL_LANG variable matters; a Windows UI language variable must not change the result.
    assert launcher_text.language({"LANG": "en_US", "LC_ALL": "zh_CN", "USERDEFAULTUILANGUAGE": "en"}) == "ar"


def test_every_key_has_en_and_zh_and_arabic_somewhere():
    for key, entry in launcher_text.TEXT.items():
        assert entry.get("en") and entry.get("zh"), key
    guard_codes = [launch_guard.CODE_NOT_ROOT, launch_guard.CODE_WRONG_CWD, launch_guard.CODE_ENV_MISSING,
                   launch_guard.CODE_ENV_NOT_FILE]
    for code in guard_codes:
        assert code in launcher_text.TEXT, code
    for code in guard_codes:  # Arabic for guard codes comes from the guard itself
        assert launch_guard._MESSAGES_AR[code]


def test_each_language_is_pure():
    for key, entry in launcher_text.TEXT.items():
        if "ar" in entry:
            assert ARABIC.search(entry["ar"]) and not CJK.search(entry["ar"]), key
            assert not LATIN_WORD.search(entry["ar"]), key
        assert not ARABIC.search(entry["en"]) and not CJK.search(entry["en"]), key
        assert not ARABIC.search(entry["zh"]) and not LATIN_WORD.search(entry["zh"]), key
        assert CJK.search(entry["zh"]), key
    for code, ar in launch_guard._MESSAGES_AR.items():
        assert not CJK.search(ar) and not LATIN_WORD.search(ar), code


def test_text_falls_back():
    assert launcher_text.text("nope", "ar", "A") == "A"
    assert launcher_text.text("nope", "en", "A") == "A"
    assert launcher_text.text("port_busy", "ar") == launcher.MSG_PORT_BUSY


def test_arabic_constants_match_the_table():
    assert launcher_text.TEXT["port_busy"]["ar"] == launcher.MSG_PORT_BUSY
    assert launcher_text.TEXT["no_app_window"]["ar"] == launcher.MSG_NO_APP_WINDOW
    assert launcher_text.TEXT["start_failed"]["ar"] == launcher.MSG_START_FAILED
    assert launcher_text.TEXT["not_ready"]["ar"] == launcher.MSG_NOT_READY


def _run(tmp_path, lang, **kw):
    root = make_root(tmp_path)
    msgs = []
    env = {"MYHOTEL_LANG": lang} if lang else {}
    args = dict(install_root=root, cwd=root, environ=env, message=msgs.append, notice=msgs.append,
                open_browser=lambda u: None, port_busy=lambda: False, app_answers=lambda: True,
                serve=lambda: None)
    args.update(kw)
    return launcher.run(**args), msgs


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_port_busy_message_follows_language(tmp_path, lang):
    code, msgs = _run(tmp_path, lang, port_busy=lambda: True, app_answers=lambda: False)
    assert code == 2 and msgs == [launcher_text.TEXT["port_busy"][lang]]


def test_default_is_arabic(tmp_path):
    code, msgs = _run(tmp_path, None, port_busy=lambda: True, app_answers=lambda: False)
    assert msgs == [launcher.MSG_PORT_BUSY]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_wrong_folder_follows_language(tmp_path, lang):
    root = make_root(tmp_path)
    msgs = []
    code = launcher.run(install_root=root, cwd=tmp_path, environ={"MYHOTEL_LANG": lang}, message=msgs.append,
                        serve=lambda: None, port_busy=lambda: False)
    want = launch_guard._MESSAGES_AR[launch_guard.CODE_WRONG_CWD] if lang == "ar" \
        else launcher_text.TEXT["wrong_working_folder"][lang]
    assert code == 2 and msgs == [want]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_start_failed_follows_language(tmp_path, lang):
    def boom():
        raise RuntimeError("x")
    code, msgs = _run(tmp_path, lang, serve=boom)
    assert code == 3 and msgs == [launcher_text.TEXT["start_failed"][lang]]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_not_ready_follows_language(lang):
    msgs = []
    launcher._open_when_ready(lambda u: None, lambda: False, deadline_s=0.05, message=msgs.append, poll_s=0.01,
                              text=lambda k, a="": launcher_text.text(k, lang, a))
    assert msgs == [launcher_text.TEXT["not_ready"][lang]]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_fallback_notice_follows_language_through_run(monkeypatch, tmp_path, lang):
    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: None)
    monkeypatch.setattr(launcher.webbrowser, "open", lambda u: None)
    got, notices = threading.Event(), []
    root = make_root(tmp_path)
    code = launcher.run(install_root=root, cwd=root, environ={"MYHOTEL_LANG": lang}, message=lambda m: None,
                        notice=lambda m: (notices.append(m), got.set()), serve=lambda: got.wait(5),
                        port_busy=lambda: False, app_answers=lambda: True)
    assert code == 0 and notices == [launcher_text.TEXT["no_app_window"][lang]]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_start_failed_on_bad_systemexit_follows_language(tmp_path, lang):
    def bad_exit():
        raise SystemExit(1)
    code, msgs = _run(tmp_path, lang, serve=bad_exit)
    assert code == 3 and msgs == [launcher_text.TEXT["start_failed"][lang]]


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_run_hands_a_language_aware_text_function_to_the_ready_watcher(monkeypatch, tmp_path, lang):
    seen = {}
    monkeypatch.setattr(launcher, "_open_when_ready", lambda *a, **k: seen.update(k))
    _run(tmp_path, lang)
    import time
    for _ in range(50):
        if seen:
            break
        time.sleep(0.02)
    assert seen["text"]("not_ready", "") == launcher_text.TEXT["not_ready"][lang]
