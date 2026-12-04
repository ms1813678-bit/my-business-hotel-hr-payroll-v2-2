"""The installer asks the port before it writes .env, and never blames the password
for a port that has nothing listening on it.

Mo's laptop already runs an old PostgreSQL, so the port he types can hold nothing
(a new server installed but not started) or a different server. The clean-runner
proof cannot reach that case; this test pins the order that makes it right.
"""
from pathlib import Path

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "windows" / "setup.ps1"


def _text():
    return SETUP.read_text(encoding="utf-8-sig")


def test_the_port_is_probed_before_env_is_written_and_before_any_database_call():
    text = _text()
    probe = text.index("Test-PortListening -TargetHost")
    env_write = text.index('[System.IO.File]::WriteAllText(')
    database = text.index("scripts.initialize_database")
    assert probe < env_write, "the port probe must run before .env is written"
    assert probe < database, "the port probe must run before the database is touched"
    parsed = text.index("[int]::TryParse($DbPortInput")
    assert parsed < probe, "the port must be parsed before it is probed"


def test_the_port_sentence_names_the_port_and_is_arabic_first():
    text = _text()
    assert "لا توجد خدمة PostgreSQL تعمل على المنفذ {0}." in text
    assert "No PostgreSQL service is listening on port {0}." in text
    assert text.index("لا توجد خدمة PostgreSQL تعمل على المنفذ") < text.index(
        "No PostgreSQL service is listening on port")


def test_a_connection_failure_is_only_called_credentials_when_something_answered():
    text = _text()
    failure = text[text.index("scripts.initialize_database"):]
    assert failure.index('Write-SetupFailure "port"') < failure.index('Write-SetupFailure "credentials"')
    assert "$null -ne $PortListening -and -not $PortListening" in failure
