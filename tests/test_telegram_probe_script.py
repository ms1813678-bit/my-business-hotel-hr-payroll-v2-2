"""Telegram real-send probe: script behaviour with the network mocked, and workflow safety."""
from __future__ import annotations

import importlib.util
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "verification" / "telegram_probe" / "send_one_alert.py"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-telegram-probe.yml"
TOKEN = "123456789:AAFAKE_TOKEN_for_tests_only"


def _load():
    spec = importlib.util.spec_from_file_location("send_one_alert", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def probe(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/x")
    monkeypatch.setenv("SESSION_SECRET", "x" * 40)
    from app import telegram_alerts

    calls = []

    def fake_api(token, method, payload):
        calls.append((token, method, payload))
        if method == "getUpdates":
            return {"ok": True, "result": fake_api.updates}
        return {"ok": True, "result": {}}

    fake_api.updates = []
    monkeypatch.setattr(telegram_alerts, "_api_call", fake_api)
    return _load(), calls, fake_api


def test_sends_exactly_one_alert_and_prints_no_secret(probe, capsys):
    module, calls, _ = probe
    code = module.run({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "42"})
    out = capsys.readouterr()
    assert code == 0
    assert [c[1] for c in calls] == ["sendMessage"]
    assert calls[0][0] == TOKEN and calls[0][2]["chat_id"] == "42"
    assert "github_windows_probe" in calls[0][2]["text"]
    assert out.out.startswith("OK:")
    assert TOKEN not in out.out + out.err and "42" not in out.out.replace("OK", "")


def test_empty_token_fails_without_any_call(probe, capsys):
    module, calls, _ = probe
    assert module.run({"TELEGRAM_BOT_TOKEN": "  ", "TELEGRAM_CHAT_ID": "42"}) == 1
    assert calls == [] and capsys.readouterr().out.startswith("FAIL")


def _upd(chat_id, kind="private"):
    return {"message": {"chat": {"id": chat_id, "type": kind}}}


def test_discovers_a_single_private_chat(probe):
    module, calls, fake = probe
    fake.updates = [_upd(7), _upd(7), _upd(-100, "group")]
    assert module.run({"TELEGRAM_BOT_TOKEN": TOKEN}) == 0
    assert [c[1] for c in calls] == ["getUpdates", "sendMessage"]
    assert calls[1][2]["chat_id"] == "7"


@pytest.mark.parametrize("updates", [[], [_upd(1), _upd(2)], [_upd(-5, "group")]])
def test_never_guesses_the_chat(probe, updates):
    module, calls, fake = probe
    fake.updates = updates
    assert module.run({"TELEGRAM_BOT_TOKEN": TOKEN}) == 1
    assert all(c[1] != "sendMessage" for c in calls)


def test_telegram_refusal_is_a_fail(probe, monkeypatch, capsys):
    module, _calls, _ = probe
    from app import telegram_alerts

    monkeypatch.setattr(telegram_alerts, "_api_call", lambda *a, **k: None)
    assert module.run({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "1"}) == 1
    out = capsys.readouterr()
    assert out.out.startswith("FAIL") and TOKEN not in out.out + out.err


def test_workflow_is_one_path_read_only_and_never_prints_secrets():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"paths:\s*\n\s*- 'verification/telegram_probe/RUN_ONCE.txt'\s*\n", text)
    assert text.count("- '") == 1
    for forbidden in ("workflow_dispatch", "pull_request", "schedule:", "set -x", "echo ", "Write-Host",
                      "Write-Output", "ACTIONS_STEP_DEBUG", "curl", "Invoke-WebRequest"):
        assert forbidden not in text
    assert "contents: read" in text and "write" not in text.split("jobs:")[0].split("permissions:")[1]
    assert "persist-credentials: false" in text
    assert "windows-2025" in text and "branches: [ui-overhaul]" in text
    refs = re.findall(r"\$\{\{\s*secrets\.([A-Z_]+)\s*\}\}", text)
    assert sorted(refs) == ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
    # secrets appear only in the env block of the single send step
    run_blocks = text.split("run: |")[-1]
    assert "secrets." not in run_blocks
    # The one-shot trigger file stays on the branch after the probe ran (deleting it would start another
    # failing run). It must stay a short plain note and never carry a secret.
    trigger = ROOT / "verification" / "telegram_probe" / "RUN_ONCE.txt"
    if trigger.exists():
        assert _trigger_note_is_plain(trigger.read_text(encoding="utf-8"))


def test_script_never_formats_secrets_into_output():
    source = SCRIPT.read_text(encoding="utf-8")
    prints = [line for line in source.splitlines() if "print(" in line]
    assert prints
    for line in prints:
        assert not re.search(r"[{,(]\s*(token|chat_id|text|environ)\b", line.split("print(", 1)[1]), line
    assert "sys.path.insert(0, root)" in source and "parents[2]" in source
    assert source.index("sys.path.insert(0, root)") < source.index("from app import telegram_alerts")
    assert "logging" not in source and "traceback" not in source and "httpx" not in source


def _trigger_note_is_plain(note):
    """One line of plain words: a fixed character set, no long alphanumeric run (tokens, hashes) and no id-like digits."""
    note = note[:-1] if note.endswith("\n") else note
    return (re.fullmatch(r"[A-Za-z0-9 .;:_/()-]{1,200}", note) is not None
            and re.search(r"[A-Za-z0-9]{12,}", note) is None
            and re.search(r"[0-9]{6,}|-[0-9]{5,}", note) is None)


@pytest.mark.parametrize("note,ok", [
    ("one-shot trigger for windows-telegram-probe.yml (second attempt); delete after the run\n", True),
    ("second attempt", True),
    ("", False),
    ("a" * 201, False),
    ("two\nlines", False),
    ("ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4", False),
    ("ghp_ABCDEFGHIJKLMN", False),
    ("token-A1b2C3d4E5f6G7", False),
    ("token_" + "0123456789abcdef", False),
    ("hex 0123456789abcdef", False),
    ("b64 QUJDREVGR0hJSktMTQ==", False),
    ("token 123456789:AAAAAAAAAAAAAAAAAAAAAAAAA", False),
    ("-1001234567890", False),
    ("123456789", False),
    ("chat id 1001234567890", False),
    ("chat -10012", False),
    ("sha " + "0123456789abcdef" * 4, False),
    ("QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo=", False),
    ("non ascii \u0645", False),
    ("a=b", False),
])
def test_trigger_note_rule(note, ok):
    assert _trigger_note_is_plain(note) is ok
